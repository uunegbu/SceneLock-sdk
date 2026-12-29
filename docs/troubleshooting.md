# Troubleshooting

## Project cannot be opened

Check that the target directory contains `.scenelock/project.json` and the current World State file. Do not edit project JSON by hand unless you understand the public contracts. Use `open_project` or `openProject` to validate the project.

## Bundle export says an asset is missing

A project asset reference may point to a file that was moved or deleted. Restore the file to the project asset library or export metadata-only with `include_assets=False` and manage the media separately. Do not manually change a checksum to hide the mismatch.

## Bundle import reports a checksum error

The included asset bytes do not match the SHA-256 value in the manifest. Re-export from the original project or restore an unmodified copy of the asset. Do not bypass checksum validation for a production hand-off.

## TypeScript cannot find the package

Run `npm ci` and `npm run build` from `packages/typescript`. While developing from this repository, import from the local package. A public npm install is only available after an actual registry release.

## Python cannot find schemas

Install the Python package from `packages/python` rather than importing directly from an incomplete source path. The wheel must contain the canonical schema files under `scenelock/contracts/v1`.

## Provider authentication fails

Confirm that the selected adapter has the correct provider key and endpoint configuration. Keep keys in environment variables or a secret manager. Do not paste keys into project files or logs. Provider-side permissions, quotas, endpoint versions and model availability are controlled by the provider.

## Live stream does not connect

The SDK provides transport interfaces, not a universal camera connection service. Confirm that the host application supplies a working StreamSource or GStreamer pipeline, that the required system plugins are installed, and that the camera credentials and network route are valid. WebRTC signaling is managed by the host application.

## Premiere panel is not visible

Confirm Premiere Pro 26.2 or later, developer mode and UXP Developer Tool setup. Load the plugin from `integrations/premiere-uxp/manifest.json`. CI checks do not replace testing inside Premiere.

## GPU performance differs from CI

The synthetic CPU benchmark is a regression baseline, not a GPU or production-camera certification. Run the H7 workstation procedure using the actual model weights, device, camera streams and representative footage.
