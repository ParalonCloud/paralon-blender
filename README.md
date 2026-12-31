# ParalonCloud Render for Blender

Render the open scene on cloud GPUs, from inside Blender: one frame or the whole animation, with
Cycles or EEVEE. The frames and the MP4 come back into a folder next to your file, and your own
computer stays free.

It uses [ParalonCloud](https://paraloncloud.com/render/blender), a paid service with a free trial and no
credit card. The add-on itself is free and open source.

![The add-on's panel in Blender, with an animation at 31 of 72 frames, over an illustration of a dragon](docs/addon.jpg)

## Install

Blender 4.2 or newer.

Open **[paraloncloud.com/render/blender-addon](https://paraloncloud.com/render/blender-addon)** and drag the
button into Blender. The first time, press **Add Repository**, tick **Check for Updates on Startup**, press
**Create**, then drag the button in again. Without the tick, Blender does not look for new versions by itself.

Or download `paraloncloud.zip` from the [latest release](https://github.com/ParalonCloud/paralon-blender/releases/latest)
and drop it into Blender, or use **Preferences → Get Extensions → Install from Disk**.

## Use

1. **Properties → Render → ParalonCloud → Connect.** Your browser opens; sign in and approve.
2. **Render Frame** or **Render Animation**. The add-on packs a copy of the scene and sends it. Your open
   file is not changed.
   **Test First**, for an animation of 10 frames or more, renders 6 frames of it at final quality and
   shows what the rest costs. **Render the Rest** goes on in the same render: they are not paid again.
   With more than one camera in the scene, tick the ones to render under **Cameras**, up to 20. None
   ticked: the scene's own camera, as in Blender.
3. Keep working. The panel shows the progress and the cost, and each frame is saved in `renders/` next to
   your `.blend` as soon as it is finished. In an animation from several cameras, each camera has a folder of its own.

Engine, samples, resolution, frame range and PNG, JPEG or OpenEXR come from your scene. A render uses your
free minutes first, then your credits.

## What it sends

Textures, fonts and linked `.blend` files are packed into the copy. What a `.blend` cannot hold goes beside
it in a ZIP, which the add-on makes by itself: baked simulations (cloth, particles, rigid bodies, fluid and
smoke, geometry nodes), Alembic, USD, VDB and image sequences, videos. The whole project can have 20 GB, and
40 GB unpacked.

A file that is not found and a simulation that is not baked are listed before anything is sent, and you
choose whether to render without them. Add-ons you use to build the scene are not installed in the cloud.

## Development

`sh build.sh` makes the zip, `sh tests/run.sh` runs the tests; both need `blender` in the PATH.
A release is a tag `vX.Y.Z` that matches `blender_manifest.toml` and `api.py`.

GPL-3.0-or-later. Security: see [SECURITY.md](SECURITY.md).
