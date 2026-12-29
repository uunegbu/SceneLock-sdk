"""Create a local SceneLock project and export a portable bundle."""
from pathlib import Path

from scenelock import create_project, export_project_bundle, import_project_bundle

project_path = Path("./productions/my-film")
project = create_project(project_path, "My Film", "A portable SceneLock example")

project.create_entity(
    {
        "name": "Mara",
        "entity_type": "character",
        "visual_traits": {
            "kind": "character",
            "description": "A woman with short dark hair.",
        },
        "reference_assets": [],
        "outfits": [],
        "metadata": {},
    }
)

bundle = export_project_bundle(project, "./exports/my-film.scenelock")
restored = import_project_bundle(bundle, "./restored/my-film")

print("Exported:", bundle)
print("Restored project:", restored.get_project()["name"])
