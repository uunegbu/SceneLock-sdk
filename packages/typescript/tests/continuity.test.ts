import {describe,expect,it} from "vitest";
import {mkdtemp,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {randomUUID} from "node:crypto";
import {ContinuityPipeline,createProject,type ObservationProvider} from "../src/index.js";

async function setupMarket() {
  const root=await mkdtemp(join(tmpdir(),"scenelock-market-"));
  const project=await createProject(join(root,"project"),"Market scene");
  const sceneId=randomUUID();
  await project.createScene({scene_id:sceneId,environment:{place:"open market"}});
  const people=[];
  for(const [name,kind] of [["Maya","character"],["John","character"],["Market seller","character"],
    ["Background buyer","character"],["Market basket","prop"]]) {
    people.push(await project.createEntity({project_id:(await project.getProject()).id,name,entity_type:kind,
      visual_traits:{kind,description:name+" reference appearance"}}));
  }
  const world=await project.createWorldState({summary:"Approved market layout",
    entity_states:people.map(p=>({entity_id:p.id,state:{}})),scene_state:{scene_id:sceneId}});
  const transition=await project.proposeStateTransition(String(world.id),"Approve market layout");
  await project.approveStateTransition(String(transition.id),randomUUID());
  const approved=await project.getWorldState(String(world.id));
  const asset={id:randomUUID(),kind:"video",uri:"scenelock://assets/market-shot.mp4"};
  const ids=people.map(p=>String(p.id));
  const first=await project.createShot({scene_id:sceneId,original_prompt:"Maya speaks with John in a market.",
    intent:{action:"Maya speaks to John as the market continues."},entity_ids:ids,
    world_state_id:approved.id,imported_asset:asset});
  const positions=[[0,0,0],[1,0,0],[2,0,0],[3,0,0],[4,0,0]];
  const interaction={participants:people.map((p,i)=>({entity_id:p.id,role:p.entity_type==="prop"?"observer":"participant",
    world_position:{x:positions[i][0],y:positions[i][1],z:positions[i][2]}})),camera_axis:"Maya-John",camera_side:"A"};
  const pipeline=new ContinuityPipeline(project);
  const baseline=await pipeline.createBaseline(sceneId,String(first.id),interaction,"director-1");
  const shot=await project.createShot({scene_id:sceneId,original_prompt:"Reverse angle in the same market.",
    intent:{action:"Maya responds to John; market remains consistent."},entity_ids:ids,
    world_state_id:approved.id,imported_asset:asset});
  return {root,project,pipeline,people,baseline,shot,asset,positions};
}
function observed(shot:any,asset:any,people:any[],positions:number[][],omit:string[]=[],duplicates:string[]=[]):any {
  const rows=people.filter(p=>!omit.includes(p.id)).map(p=>({entity_id:p.id,attributes:{identity_match:true},confidence:0.99}));
  for(const p of people.filter(x=>duplicates.includes(x.id))) rows.push({entity_id:p.id,attributes:{identity_match:true},confidence:0.99});
  const participants=people.filter(p=>!omit.includes(p.id)).map(p=>{
    const pos=positions[people.indexOf(p)];
    return {entity_id:p.id,role:p.entity_type==="prop"?"observer":"participant",world_position:{x:pos[0],y:pos[1],z:pos[2]}};
  });
  return {id:randomUUID(),shot_id:shot.id,observed_at:new Date().toISOString(),
    entity_observations:rows,interaction_state:{participants,camera_axis:"Maya-John",camera_side:"A"},scene_state:{scene_id:shot.scene_id,environment:{place:"open market"}},source_asset:asset,evaluator_version:"test-observer-1"};
}
describe("M6 continuity pipeline",()=>{
  it("preserves the full market cast and spatial anchors",async()=>{
    const x=await setupMarket();
    try {
      expect(x.baseline.entity_snapshots).toHaveLength(5);
      const state=await x.pipeline.recordObservedState(observed(x.shot,x.asset,x.people,x.positions));
      const report=await x.pipeline.evaluate(String(x.shot.id),String(state.id));
      expect(report.decision).toBe("pass");
      expect(report.overall_score).toBe(1);
      expect(await x.pipeline.getBaseline(String(x.baseline.scene_id))).toEqual(x.baseline);
      expect(await x.pipeline.getReport(String(report.id))).toEqual(report);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
  it("fails when a market extra is displaced",async()=>{
    const x=await setupMarket();
    try {
      const moved=x.positions.map(p=>[...p]); moved[3]=[7,0,0];
      const state=await x.pipeline.recordObservedState(observed(x.shot,x.asset,x.people,moved));
      const report=await x.pipeline.evaluate(String(x.shot.id),String(state.id));
      expect(report.decision).toBe("fail");
      expect(report.violations.some((v:any)=>v.code==="spatial_position_drift"&&v.hard_gate)).toBe(true);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
  it("fails for missing or duplicated expected people",async()=>{
    const x=await setupMarket();
    try {
      const missing=await x.pipeline.recordObservedState(observed(x.shot,x.asset,x.people,x.positions,[String(x.people[3].id)]));
      expect((await x.pipeline.evaluate(String(x.shot.id),String(missing.id))).decision).toBe("fail");
      const duplicate=await x.pipeline.recordObservedState(observed(x.shot,x.asset,x.people,x.positions,[],[String(x.people[4].id)]));
      expect((await x.pipeline.evaluate(String(x.shot.id),String(duplicate.id))).decision).toBe("fail");
      const duplicateTrack=observed(x.shot,x.asset,x.people,x.positions);
      duplicateTrack.interaction_state.participants.push(duplicateTrack.interaction_state.participants[0]);
      const trackState=await x.pipeline.recordObservedState(duplicateTrack);
      const trackReport=await x.pipeline.evaluate(String(x.shot.id),String(trackState.id));
      expect(trackReport.violations.some((v:any)=>v.code==="duplicate_spatial_track")).toBe(true);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
  it("keeps off-camera extras in the canonical scene baseline",async()=>{
    const x=await setupMarket();
    try {
      const closeup=await x.project.createShot({scene_id:x.baseline.scene_id,original_prompt:"Close-up of Maya and John.",
        intent:{action:"Maya listens to John."},entity_ids:[x.people[0].id,x.people[1].id],
        world_state_id:x.baseline.world_state_id,imported_asset:x.asset});
      const state=await x.pipeline.recordObservedState(observed(closeup,x.asset,x.people.slice(0,2),x.positions.slice(0,2)));
      expect((await x.pipeline.evaluate(String(closeup.id),String(state.id))).decision).toBe("pass");
      expect((await x.pipeline.getBaseline(String(x.baseline.scene_id))).entity_snapshots).toHaveLength(5);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
  it("requires an explicit camera-axis crossing and reports environment drift",async()=>{
    const x=await setupMarket();
    try {
      const crossed=observed(x.shot,x.asset,x.people,x.positions);
      crossed.interaction_state.camera_side="crossing";
      const first=await x.pipeline.recordObservedState(crossed);
      expect((await x.pipeline.evaluate(String(x.shot.id),String(first.id))).decision).toBe("fail");
      const intentional=observed(x.shot,x.asset,x.people,x.positions);
      intentional.interaction_state.camera_side="B";
      intentional.interaction_state.intentional_axis_crossing=true;
      intentional.scene_state.environment.place="different street";
      intentional.entity_observations[4].attributes.prop_state_match=false;
      const second=await x.pipeline.recordObservedState(intentional);
      const report=await x.pipeline.evaluate(String(x.shot.id),String(second.id));
      expect(report.decision).toBe("fail");
      expect(report.violations.some((v:any)=>v.code==="scene_environment_drift")).toBe(true);
      expect(report.violations.some((v:any)=>v.code==="prop_state_mismatch")).toBe(true);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
  it("accepts movement recorded in a newly approved WorldState",async()=>{
    const x=await setupMarket();
    try {
      const moved=[6,0,0];
      const world=await x.project.createWorldState({summary:"Seller moves to new stall",
        entity_states:x.people.map((p,i)=>({entity_id:p.id,state:{world_position:{x:i===3?moved[0]:x.positions[i][0],y:0,z:0}}})),
        scene_state:{scene_id:x.baseline.scene_id,environment:{place:"open market"}}});
      const transition=await x.project.proposeStateTransition(String(world.id),"Approve seller movement");
      await x.project.approveStateTransition(String(transition.id),randomUUID());
      await x.project.updateShot(String(x.shot.id),{world_state_id:world.id});
      const positions=x.positions.map(p=>[...p]); positions[3]=moved;
      const state=await x.pipeline.recordObservedState(observed(x.shot,x.asset,x.people,positions));
      expect((await x.pipeline.evaluate(String(x.shot.id),String(state.id))).decision).toBe("pass");
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
  it("keeps baselines immutable",async()=>{
    const x=await setupMarket();
    try {
      await expect(x.pipeline.createBaseline(String(x.baseline.scene_id),String(x.baseline.establishing_shot_id),
        x.baseline.interaction_state,"director-2")).rejects.toThrow(/immutable/);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
  it("runs a supplied observer and persists its report",async()=>{
    const x=await setupMarket();
    try {
      const observer:ObservationProvider={evaluatorVersion:"test-observer-1",
        async observe(shot,asset){return {observed_state:observed(shot,asset,x.people,x.positions),evidence:[]};}};
      const report=await x.pipeline.inspect(String(x.shot.id),observer);
      expect(report.decision).toBe("pass");
      expect(await x.pipeline.listObservedStates(String(x.shot.id))).toHaveLength(1);
      expect(await x.pipeline.listReports(String(x.shot.id))).toHaveLength(1);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
});


describe("explicit performance continuity",()=>{
  it("fails when an explicitly forbidden facial expression is observed",async()=>{
    const x=await setupMarket();
    try {
      const intent={...(x.shot.intent as Record<string,unknown>),entity_performance:[{
        entity_id:x.people[0].id,emotional_intent:"angry",forbidden_expressions:["smiling","laughing"]
      }]};
      await x.project.updateShot(String(x.shot.id),{intent});
      const compilation=await x.project.compilePrompt(String(x.shot.id));
      expect(String(compilation.compiled_prompt)).toContain("must not show smiling");
      const payload=observed(x.shot,x.asset,x.people,x.positions);
      payload.entity_observations[0].attributes.observed_facial_expression="smiling";
      const state=await x.pipeline.recordObservedState(payload);
      const report=await x.pipeline.evaluate(String(x.shot.id),String(state.id));
      expect(report.decision).toBe("fail");
      expect(report.violations.some((v:any)=>v.code==="facial_expression_mismatch")).toBe(true);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
  it("does not infer expression rules from emotional intent alone",async()=>{
    const x=await setupMarket();
    try {
      const intent={...(x.shot.intent as Record<string,unknown>),entity_performance:[{entity_id:x.people[0].id,emotional_intent:"angry"}]};
      await x.project.updateShot(String(x.shot.id),{intent});
      const payload=observed(x.shot,x.asset,x.people,x.positions);
      payload.entity_observations[0].attributes.observed_facial_expression="smiling";
      const state=await x.pipeline.recordObservedState(payload);
      const report=await x.pipeline.evaluate(String(x.shot.id),String(state.id));
      expect(report.violations.some((v:any)=>v.code==="facial_expression_mismatch")).toBe(false);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
});


describe("blocking evidence completeness",()=>{
  it("routes missing explicit blocking evidence to review",async()=>{
    const x=await setupMarket();
    try {
      const intent={...(x.shot.intent as Record<string,unknown>),blocking:[{entity_id:x.people[0].id,action:"stands beside John"}]};
      await x.project.updateShot(String(x.shot.id),{intent});
      const state=await x.pipeline.recordObservedState(observed(x.shot,x.asset,x.people,x.positions));
      const report=await x.pipeline.evaluate(String(x.shot.id),String(state.id));
      expect(report.decision).toBe("review");
      expect(report.violations.some((v:any)=>v.code==="blocking_unverified")).toBe(true);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
});


describe("emotional expression continuity",()=>{
  it("flags a smile that contradicts an explicitly angry performance",async()=>{
    const x=await setupMarket();
    try {
      const intent={...(x.shot.intent as Record<string,unknown>),entity_performance:[{
        entity_id:x.people[0].id,emotional_intent:"angry"
      }]};
      await x.project.updateShot(String(x.shot.id),{intent});
      const payload=observed(x.shot,x.asset,x.people,x.positions);
      payload.entity_observations[0].attributes.observed_facial_expression="smiling";
      const state=await x.pipeline.recordObservedState(payload);
      const report=await x.pipeline.evaluate(String(x.shot.id),String(state.id));
      expect(report.decision).toBe("fail");
      expect(report.violations.some((v:any)=>v.code==="emotional_expression_conflict")).toBe(true);
    } finally { await rm(x.root,{recursive:true,force:true}); }
  });
});
