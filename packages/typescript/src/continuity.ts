/** Local-first scene population baselines and observed continuity evaluation. */
import { randomUUID } from "node:crypto";
import { mkdir, open, readFile, rename, rm, stat, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { validateContract } from "./index.js";
import { LocalProject, ProjectDataError } from "./project.js";
type Json = Record<string, any>;
const now=():string=>new Date().toISOString();
function stable(value:any):string {
  if(Array.isArray(value)) return "["+value.map(stable).join(",")+"]";
  if(value&&typeof value==="object") return "{"+Object.keys(value).sort().map(k=>JSON.stringify(k)+":"+stable(value[k])).join(",")+"}";
  return JSON.stringify(value);
}
function position(v:any):[number,number,number]|null {
  if(!v||!["x","y","z"].every(k=>typeof v[k]==="number")) return null;
  return [v.x,v.y,v.z];
}
async function readObject(path:string):Promise<Json> {
  const v:unknown=JSON.parse(await readFile(path,"utf8"));
  if(!v||typeof v!=="object"||Array.isArray(v)) throw new ProjectDataError("Expected JSON object: "+path);
  return v as Json;
}
async function writeObject(path:string,value:Json):Promise<void> {
  await mkdir(dirname(path),{recursive:true});
  const temp=join(dirname(path),`.${randomUUID()}.tmp`);
  try { await writeFile(temp,JSON.stringify(value,null,2)+"\n",{encoding:"utf8",flag:"wx"}); await rename(temp,path); }
  catch { await rm(temp,{force:true}); throw new ProjectDataError("Could not persist continuity data: "+path); }
}
async function locked<T>(root:string,task:()=>Promise<T>):Promise<T> {
  await mkdir(root,{recursive:true});
  const path=join(root,".write.lock"),deadline=Date.now()+3000;
  let handle:Awaited<ReturnType<typeof open>>|undefined;
  while(!handle) {
    try { handle=await open(path,"wx",0o600); await handle.writeFile(String(process.pid)); }
    catch(e) {
      if((e as NodeJS.ErrnoException).code!=="EEXIST") throw e;
      if(Date.now()>=deadline) throw new ProjectDataError("Timed out waiting for project lock");
      await new Promise(r=>setTimeout(r,50));
    }
  }
  try { return await task(); } finally { await handle.close(); await rm(path,{force:true}); }
}
export interface ObservationProvider {
  readonly evaluatorVersion:string;
  observe(shot:Json,sourceAsset:Json):Promise<{observed_state:Json;evidence?:Json[]}>;
}
export interface ContinuityEvaluationOptions {
  positionTolerance?:number; minimumConfidence?:number; evidence?:Json[];
}
export class ContinuityPipeline {
  private readonly root:string;
  private readonly baselines:string;
  private readonly observations:string;
  private readonly reports:string;
  constructor(readonly project:LocalProject) {
    this.root=project.metadataPath;
    this.baselines=join(this.root,"continuity","baselines");
    this.observations=join(this.root,"observed-states");
    this.reports=join(this.root,"continuity","reports");
  }
  async createBaseline(sceneId:string,shotId:string,interaction:Json,approvedBy:string):Promise<Json> {
    await this.project.getScene(sceneId);
    const shot=await this.project.getShot(shotId);
    if(shot.scene_id!==sceneId) throw new ProjectDataError("Establishing shot belongs to another scene");
    const world=await this.project.getWorldState(String(shot.world_state_id));
    if(world.status!=="approved") throw new ProjectDataError("Baseline requires an approved WorldState");
    if(!approvedBy.trim()) throw new ProjectDataError("approvedBy is required");
    validateContract("SceneInteractionState",interaction);
    const people=interaction.participants as Json[],ids=people.map(x=>String(x.entity_id));
    if(new Set(ids).size!==ids.length) throw new ProjectDataError("Baseline participants must be unique");
    if(ids.some(id=>!(shot.entity_ids as string[]).includes(id))) throw new ProjectDataError("All baseline participants must be in establishing shot entity_ids");
    const states=new Map((world.entity_states as Json[]).map(x=>[String(x.entity_id),x]));
    const snapshots:Json[]=[];
    for(const person of people) {
      const id=String(person.entity_id),state=states.get(id);
      if(!state) throw new ProjectDataError(`Baseline participant ${id} is absent from WorldState`);
      const pos=position(person.world_position);
      if(!pos) throw new ProjectDataError(`Baseline participant ${id} requires world_position`);
      const entity=await this.project.getEntity(id);
      snapshots.push({entity_id:id,entity_type:entity.entity_type,name:entity.name,visual_traits:entity.visual_traits,
        outfit_id:state.outfit_id??entity.default_outfit_id??null,state:state.state??{},
        world_position:{x:pos[0],y:pos[1],z:pos[2]}});
    }
    const baseline:Json={id:randomUUID(),project_id:(await this.project.getProject()).id,
      scene_id:sceneId,establishing_shot_id:shotId,world_state_id:world.id,created_at:now(),
      approved_by:approvedBy.trim(),interaction_state:interaction,entity_snapshots:snapshots,
      scene_snapshot:await this.project.getScene(sceneId)};
    validateContract("SceneContinuityBaseline",baseline);
    const path=join(this.baselines,sceneId+".json");
    await locked(this.root,async()=>{
      try { await stat(path); throw new ProjectDataError("Scene baseline is immutable once created"); }
      catch(e) { if(e instanceof ProjectDataError) throw e; if((e as NodeJS.ErrnoException).code!=="ENOENT") throw e; }
      await writeObject(path,baseline);
    });
    return baseline;
  }
  async getBaseline(sceneId:string):Promise<Json> {
    const item=await readObject(join(this.baselines,sceneId+".json"));
    validateContract("SceneContinuityBaseline",item);
    if(item.scene_id!==sceneId||item.project_id!==(await this.project.getProject()).id) throw new ProjectDataError("Baseline identity mismatch");
    return item;
  }
  async listBaselines():Promise<Json[]> {
    let names:string[];
    try { names=await (await import("node:fs/promises")).readdir(this.baselines); }
    catch(e) { if((e as NodeJS.ErrnoException).code==="ENOENT") return []; throw e; }
    return Promise.all(names.filter(x=>x.endsWith(".json")).sort().map(x=>this.getBaseline(x.slice(0,-5))));
  }
  async recordObservedState(observed:Json):Promise<Json> {
    validateContract("ObservedState",observed);
    const shot=await this.project.getShot(String(observed.shot_id));
    if(!shot.imported_asset||(shot.imported_asset as Json).id!==(observed.source_asset as Json).id) {
      throw new ProjectDataError("ObservedState source_asset must match shot.imported_asset");
    }
    if(observed.interaction_state) validateContract("SceneInteractionState",observed.interaction_state);
    const path=join(this.observations,String(observed.id)+".json");
    await locked(this.root,async()=>{
      try { await stat(path); throw new ProjectDataError("ObservedState IDs are immutable"); }
      catch(e) { if(e instanceof ProjectDataError) throw e; if((e as NodeJS.ErrnoException).code!=="ENOENT") throw e; }
      await writeObject(path,observed);
    });
    return observed;
  }
  async getObservedState(id:string):Promise<Json> {
    const item=await readObject(join(this.observations,id+".json"));
    validateContract("ObservedState",item);
    if(item.id!==id) throw new ProjectDataError("ObservedState identity mismatch");
    return item;
  }
  async listObservedStates(shotId?:string):Promise<Json[]> {
    let names:string[];
    try { names=await (await import("node:fs/promises")).readdir(this.observations); }
    catch(e) { if((e as NodeJS.ErrnoException).code==="ENOENT") return []; throw e; }
    const items=await Promise.all(names.filter(x=>x.endsWith(".json")).sort().map(x=>this.getObservedState(x.slice(0,-5))));
    return items.filter(x=>shotId===undefined||x.shot_id===shotId);
  }
  async inspect(shotId:string,provider:ObservationProvider):Promise<Json> {
    const shot=await this.project.getShot(shotId),asset=shot.imported_asset as Json|undefined;
    if(!asset) throw new ProjectDataError("Shot has no imported_asset to inspect");
    const result=await provider.observe(shot,asset);
    if(!result||typeof result!=="object") throw new ProjectDataError("ObservationProvider must return an object");
    const observed=result.observed_state as Json|undefined;
    if(!observed||observed.evaluator_version!==provider.evaluatorVersion) throw new ProjectDataError("Observer must return observed_state with its declared evaluatorVersion");
    const saved=await this.recordObservedState(observed);
    return this.evaluate(shotId,String(saved.id),{evidence:result.evidence??[]});
  }
  async evaluate(shotId:string,observedId:string,options:ContinuityEvaluationOptions={}):Promise<Json> {
    const tolerance=options.positionTolerance??0.25,confidence=options.minimumConfidence??0.60;
    if(tolerance<0||confidence<0||confidence>1) throw new Error("Invalid continuity evaluation thresholds");
    const shot=await this.project.getShot(shotId),observed=await this.getObservedState(observedId);
    if(observed.shot_id!==shotId) throw new ProjectDataError("ObservedState belongs to another shot");
    const baseline=await this.getBaseline(String(shot.scene_id));
    const world=await this.project.getWorldState(String(shot.world_state_id));
    if(world.status!=="approved") throw new ProjectDataError("Evaluation requires an approved WorldState");
    const base=new Map((baseline.entity_snapshots as Json[]).map(x=>[String(x.entity_id),x]));
    const current=new Map<string,Json>((world.entity_states as Json[]).map(x=>[String(x.entity_id),x]));
    const items=observed.entity_observations as Json[]??[],counts=new Map<string,number>();
    for(const item of items) counts.set(String(item.entity_id),(counts.get(String(item.entity_id))??0)+1);
    const actual=new Map(items.map(x=>[String(x.entity_id),x]));
    const interaction=observed.interaction_state??{};
    const spatialParticipants=(interaction.participants??[]) as Json[];
    const spatialIds=spatialParticipants.map(x=>String(x.entity_id));
    const positions=new Map<string,[number,number,number]|null>(
      spatialParticipants.map(x=>[String(x.entity_id),position(x.world_position)]));
    const violations:Json[]=[],penalties:Record<string,number[]>={scene_population:[],identity:[],spatial:[],outfit:[],confidence:[],props:[],gaze:[],dialogue:[],action:[],performance:[],blocking:[]};
    const performanceIntent=new Map<string,Json>(((shot.intent as Json)?.entity_performance??[]).map((x:Json):[string,Json]=>[String(x.entity_id),x]));
    const blockingIntent=new Set<string>(((shot.intent as Json)?.blocking??[]).map((x:Json)=>String(x.entity_id)));
    const policy=(shot.continuity_policy??{}) as Json;
    const gates=new Set<string>(policy.hard_gates??["missing_expected_entity","unregistered_scene_entity","duplicate_entity","duplicate_spatial_track","unexpected_entity","spatial_position_drift","identity_mismatch","outfit_mismatch","prop_state_mismatch","camera_axis_crossing","scene_environment_drift","facial_expression_mismatch","vocal_delivery_mismatch","blocking_mismatch","emotional_expression_conflict"]);
    const weight:Record<string,number>={info:0,low:0.05,medium:0.10,high:0.20,critical:0.35};
    const add=(code:string,dimension:string,severity:string,message:string)=>{
      const hard=gates.has(code),level=hard?"critical":severity;
      violations.push({code,dimension,severity:level,message,hard_gate:hard});
      (penalties[dimension]??(penalties[dimension]=[])).push(weight[level]);
    };
    const required=new Set<string>(shot.entity_ids as string[]);
    for(const id of required) {
      if(!base.has(id)) add("unregistered_scene_entity","scene_population","high",`Shot entity ${id} is not in the scene baseline.`);
      else if(!actual.has(id)) add("missing_expected_entity","scene_population","high",`Expected entity ${(base.get(id)?.name??id)} is missing from the observed shot.`);
    }
    for(const [id,count] of counts) {
      if(count>1) add("duplicate_entity","identity","high",`Entity ${id} was detected ${count} times.`);
      if(!base.has(id)) add("unexpected_entity","scene_population","medium",`Observed entity ${id} is not registered in the scene baseline.`);
    }
    if(!observed.interaction_state) add("interaction_state_missing","spatial","medium","No participant positions supplied; spatial continuity cannot be verified.");
    if(new Set(spatialIds).size!==spatialIds.length) add("duplicate_spatial_track","spatial","high","An entity has more than one observed spatial track in this shot.");
    const baseCamera=baseline.interaction_state??{},seenCamera=observed.interaction_state??{};
    if(seenCamera.camera_side==="crossing"&&!seenCamera.intentional_axis_crossing) {
      add("camera_axis_crossing","spatial","high","Camera crossed the established scene axis without an explicit intentional crossing.");
    } else if(["A","B"].includes(baseCamera.camera_side)&&["A","B"].includes(seenCamera.camera_side)
      &&baseCamera.camera_side!==seenCamera.camera_side&&!seenCamera.intentional_axis_crossing) {
      add("camera_axis_crossing","spatial","high","Camera crossed the established scene axis without an explicit intentional crossing.");
    }
    const expectedScene={...baseline.scene_snapshot,...(world.scene_state??{})},actualScene=observed.scene_state;
    if(!actualScene&&["scene_id","location_entity_id","time_of_day","weather","lighting","environment"].some(k=>k in expectedScene)) {
      add("scene_environment_unverified","environment","medium","Observed scene environment was not supplied.");
    } else if(actualScene) {
      for(const key of ["scene_id","location_entity_id","time_of_day","weather","lighting","environment"]) {
        if(key in expectedScene&&!(key in actualScene)) {
          add("scene_environment_unverified","environment","medium",`Observer did not provide scene ${key}.`);
        } else if(key in expectedScene&&stable(expectedScene[key])!==stable(actualScene[key])) {
          add("scene_environment_drift","environment","high",`Observed scene ${key} differs from approved scene state.`);
        }
      }
    }
    for(const [id,item] of actual) {
      const expected=base.get(id); if(!expected) continue;
      if(item.attributes?.identity_match===false||item.attributes?.appearance_match===false) add("identity_mismatch","identity","high",`Observed appearance differs from registered identity for ${expected.name}.`);
      if(item.attributes?.prop_state_match===false) add("prop_state_mismatch","props","high",`Observed prop state differs from approved state for ${expected.name}.`);
      if(item.attributes?.gaze_match===false) add("gaze_mismatch","gaze","medium",`Gaze direction differs from shot intent for ${expected.name}.`);
      if(item.attributes?.dialogue_match===false) add("dialogue_mismatch","dialogue","high",`Observed dialogue attribution differs for ${expected.name}.`);
      if(item.attributes?.action_match===false) add("action_mismatch","action","medium",`Observed action differs from shot intent for ${expected.name}.`);
      const intent=performanceIntent.get(id)??{};
      const expression=item.attributes?.observed_facial_expression;
      const expectedExpression=intent.facial_expression;
      const forbidden=new Set<string>(intent.forbidden_expressions??[]);
      const emotionalIntent=String(intent.emotional_intent??"").trim().toLowerCase();
      if(item.attributes?.performance_consistency_match===false||(emotionalIntent==="angry"&&["smiling","laughing","grinning"].includes(String(expression)))) add("emotional_expression_conflict","performance","high",`Observed expression for ${expected.name} conflicts with the filmmaker's explicit emotional direction.`);
      if((expectedExpression||forbidden.size>0||emotionalIntent==="angry")&&!expression) add("facial_expression_unverified","performance","medium",`Facial expression for ${expected.name} was not verified against explicit shot direction.`);
      else if((expectedExpression&&expression!==expectedExpression)||(expression&&forbidden.has(expression))) add("facial_expression_mismatch","performance","high",`Observed facial expression for ${expected.name} conflicts with an explicit filmmaker constraint.`);
      const expectedDelivery=intent.vocal_delivery,observedDelivery=item.attributes?.observed_vocal_delivery;
      if(expectedDelivery&&!observedDelivery) add("vocal_delivery_unverified","performance","medium",`Vocal delivery for ${expected.name} was not verified against explicit shot direction.`);
      else if(expectedDelivery&&observedDelivery!==expectedDelivery) add("vocal_delivery_mismatch","performance","high",`Observed vocal delivery for ${expected.name} differs from the filmmaker's explicit direction.`);
      if(blockingIntent.has(id)&&item.attributes?.blocking_match===false) add("blocking_mismatch","blocking","high",`Observed blocking for ${expected.name} differs from explicit shot blocking.`);
      else if(blockingIntent.has(id)&&item.attributes?.blocking_match!==true) add("blocking_unverified","blocking","medium",`Blocking for ${expected.name} was not verified against explicit shot blocking.`);
      if(Number(item.confidence)<confidence) add("low_observation_confidence","confidence","low",`Observation confidence for ${expected.name} is below ${confidence.toFixed(2)}.`);
      const state=current.get(id)?.state??{};
      const expectedPos=position(state.world_position)??position(expected.world_position),actualPos=positions.get(id);
      if(expectedPos&&!actualPos) add("position_unverified","spatial","medium",`No observed spatial anchor supplied for ${expected.name}.`);
      else if(expectedPos&&actualPos) {
        const distance=Math.hypot(expectedPos[0]-actualPos[0],expectedPos[1]-actualPos[1],expectedPos[2]-actualPos[2]);
        if(distance>tolerance) add("spatial_position_drift","spatial","high",`${expected.name} moved ${distance.toFixed(3)} scene units from its approved anchor.`);
      }
      const outfit=current.get(id)?.outfit_id??expected.outfit_id;
      if(outfit&&item.outfit_id&&outfit!==item.outfit_id) add("outfit_mismatch","outfit","high",`Observed outfit for ${expected.name} differs from approved WorldState.`);
    }
    const evidence=options.evidence??[];
    for(const item of evidence) {
      validateContract("VisualEvidence",item);
      if(item.asset_id!==observed.source_asset.id) throw new ProjectDataError("VisualEvidence must reference observed source asset");
    }
    const score=Math.max(0,1-Object.values(penalties).flat().reduce((a,b)=>a+b,0)/Math.max(1,required.size));
    const dimensionScores=Object.fromEntries(Object.entries(penalties).map(([k,v])=>[k,Number(Math.max(0,1-v.reduce((a,b)=>a+b,0)/Math.max(1,required.size)).toFixed(4))]));
    const hard=violations.some(x=>x.hard_gate===true);
    const decision=hard?"fail":violations.length?"review":score<Number(policy.minimum_score??0.85)?"retry":"pass";
    const report:Json={id:randomUUID(),shot_id:shotId,source_asset:observed.source_asset,
      expected_world_state_id:world.id,observed_state_id:observedId,overall_score:Number(score.toFixed(4)),
      dimension_scores:dimensionScores,violations,evidence,decision,evaluator_version:"scenelock-continuity-1.0.0",created_at:now()};
    validateContract("ContinuityReport",report);
    await locked(this.root,()=>writeObject(join(this.reports,String(report.id)+".json"),report));
    return report;
  }
  async getReport(id:string):Promise<Json> {
    const item=await readObject(join(this.reports,id+".json"));
    validateContract("ContinuityReport",item);
    if(item.id!==id) throw new ProjectDataError("ContinuityReport identity mismatch");
    return item;
  }
  async listReports(shotId?:string):Promise<Json[]> {
    let names:string[];
    try { names=await (await import("node:fs/promises")).readdir(this.reports); }
    catch(e) { if((e as NodeJS.ErrnoException).code==="ENOENT") return []; throw e; }
    const items=await Promise.all(names.filter(x=>x.endsWith(".json")).sort().map(x=>this.getReport(x.slice(0,-5))));
    return items.filter(x=>shotId===undefined||x.shot_id===shotId);
  }
}
