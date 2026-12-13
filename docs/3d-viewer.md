# 3D viewer for Naksha designs

For: whoever builds the viewer in `/web` (Next.js + TypeScript + Three.js).
Source of the reusable parts: Dhruv's own repo [Home-Design](https://github.com/dhruvsharma06-web/Home-Design), a hand-built Three.js walkthrough of one house. Dhruv agrees to its code being ported here. Port the components listed under "Take"; do not copy anything under "Leave out".

## What the prototype viewer must do

1. Show any `plan_json` from `GET /projects/{id}/designs/{v}` in 3D: a "dollhouse" you can turn, one level at a time.
2. Let the owner walk inside a level at eye height.
3. Highlight the elements named by each finding (`findings[].element_ids`), coloured by severity.
4. Show a 2D plan of the same level next to it, or instead of it on small screens.
5. Say "Sample plan" when the response header `X-Naksha-Data-Source` contains `fixture`. Never present a sample as the owner's design.

`glb_url` is `null` for now (CONTRACT.md: "null until it is exported"), so the viewer builds the geometry in the browser from `plan_json`. Nothing else is needed from the API.

## plan_json to scene

plan_json: metres; `x` grows to the east, `y` to the north; one entry per floor in `floors[]` (`level` 0 = ground). Schema: `contracts/plan.schema.json`.

| plan_json | Scene |
|---|---|
| point `[x, y]` | `(x, levelBase, -y)`: Three.js is y-up, and its `z` points south, so flip `y` |
| `floors[i]` | one `Group` at height `level × FLOOR_TO_FLOOR` |
| `rooms[]` (`polygon`, `type`) | a floor slab from the polygon (`ShapeGeometry`, extruded by `SLAB`), coloured by `type`; a label at its centre |
| room of type `stairs` | a dog-leg stair generated from the room's rectangle, plus a hole in the slab above it |
| `walls[]` (`from`, `to`, `thickness`) | a box `length × WALL_HEIGHT × thickness`, centred on the segment and rotated to it, **cut at its openings** (below) |
| `openings[]` door | no wall from 0 to `head`; wall above `head`; optional door leaf |
| `openings[]` window | wall below `sill` and above `head`; glass and a thin frame between them |
| `columns[]` (`at`, `size`) | a box `size[0]` × `size[1]` × `WALL_HEIGHT`, centred on `at`; read `size[0]` as the x extent for now (the contract does not say, see Open questions) |

**Cutting a wall at its openings.** An opening sits on wall `wall`, starting `offset` metres from that wall's **`from` end**, measured along the wall towards `to` (decisions.md, 2026-12-11), and is `width` long. Sort a wall's openings by `offset`, then emit these pieces along the wall:
- full-height pieces between openings;
- for each opening, a lintel from `head` to `WALL_HEIGHT`;
- for windows, a sill piece from 0 to `sill`.

Some walls are drawn from east to west or north to south (the villa fixture has `f0_w_n` from `[10,12]` to `[0,12]`). Always measure from `from`, never from the smaller coordinate. `agents/architect/decompile.py` (`_span`) has the same rule in Python.

**Display constants.** These are not design data; plan_json has no storey height yet. Keep them in one file:
`FLOOR_TO_FLOOR = 3.0`, `SLAB = 0.15`, `WALL_HEIGHT = FLOOR_TO_FLOOR - SLAB`. If the viewer needs real storey heights, raise a contract change request; do not guess per plan.

**Element ids.** Keep a `Map<elementId, Object3D>` for rooms, walls, openings and columns as you build them. Findings name these ids (`f0_bed1`, `f0_wall_3`, `f0_door_2`, …), and the highlight just recolours those objects.

**Room colours by type.** Use a fixed table for the `type` values the Architect writes: living, dining, kitchen, bedroom, toilet, bathroom, puja, stairs, passage, foyer, store, utility, wash_area, balcony, family_lounge, study, guest_room, parking, courtyard, pantry, dressing, terrace. `agents/architect/layout.py` has the authoritative list (`ROOM_TYPES`). Fixtures may use others; give unknown types a neutral colour, never an error.

## Take: components to port from Home-Design

Rewrite each one in TypeScript as a pure function or a small React component. Line numbers refer to Home-Design at the time of writing.

| Component | Where in Home-Design | What to keep | Change for Naksha |
|---|---|---|---|
| Geometry helpers | `js/build.js`: `roomPts`, `rectPts`, `bbox` (l. 11–13), `box`, `slab`, `flat`, `shapeOf` (l. 123–131) | box placement, slab from a polygon with holes | plan_json polygons instead of `r: [x0,y0,x1,y1]`; flip `y` |
| Static mesh merging | `js/build.js`: `mergeStatic` (l. 132) | merge walls and slabs per level into few draw calls | keep the per-element objects (unmerged) for highlighting, or keep an id → mesh range table |
| Wall builder | `js/build.js`: `buildWall` (l. 473–521), only types `'w'`, `'win'`, `'d'` | box along a segment, rotation from `atan2`, window glazing with frame bars, door leaf on a pivot | input is a plan_json wall plus its openings (cut as above); thickness from `thickness`, not its own 0.2 / 0.12 rule |
| Stairs | `js/build.js`: `buildStairs` (l. 524–545) | dog-leg stair generated from a stair room's rectangle, slab holes above and below | heights from the display constants; stairs go up only if the next level has a `stairs` room at the same place |
| Level builder | `js/build.js`: `buildLevel` (l. 547 on) | one group per level; slab with stair holes; separate ceiling group (hidden in dollhouse view); a list of wall segments for collisions | no furniture, no site, no 0.45 m plinth |
| Materials | `js/build.js`: `mats` (l. 41 on), `PRESETS` (l. 14–19) | a few `MeshStandardMaterial`s (wall, floor, glass, frame), and the idea of a colour preset | 3–4 plain materials, no texture files for the prototype |
| Dollhouse camera and level isolation | `js/world.js` | orbit around the house, hide levels above the selected one, eased camera moves (`ease`) | drive from React state |
| Walk-inside camera with collisions | `js/world.js` (`EYE = 1.6`, the collision segments from `buildLevel`) | first-person camera at eye height that stops at walls but passes through door openings | doors come from plan_json openings |
| Day / evening lighting (optional) | `js/world.js`: `LOOKS.day`, `LOOKS.evening` | two light presets | use Three.js `RoomEnvironment` (built in, no HDR download) |
| 2D plan | `js/plan2d.js`: `roomCenter`, `wallSVG`, `render` (l. 10–161 on) | SVG plan at 1 m = 100 units, room labels, click a room | flip `y` the same way; add openings as gaps; highlight finding ids |
| Mode switching | `js/app.js`: `showHouse`, `enterLevel`, `selectFloor`, `setMode` (l. 27–45) | the three modes: whole house → one level → walk inside | React state; drop the DOM class juggling |

## Leave out

| Do not port | Why |
|---|---|
| `js/data.js`, `js/palette.js` and every B4-specific constant (room notes, product and brand names, the architect's name, the address) | they describe one private house, not Naksha designs |
| `buildSite` (terrain, neighbouring villas, trees) and `assets/env/*`, `assets/exterior*.jpg` (~13 MB) | scenery for one plot; Naksha has no site model yet |
| Furniture: `buildFurn`, `model` / `useModel`, `assets/models/*` (glTF + textures, ~20 MB), furniture editing in "Customise" | plan_json has no furniture; post-prototype |
| Lift, façade and special wall types (`'g'`, `'gp'`, `'gpf'`, `'dd'`, `'r'`, `'c'`, `'j'`, `'jd'`, fins, pergola, rod screens) | plan_json has walls, doors and windows only |
| Post-processing (`UnrealBloomPass`, `GTAOPass`, `EffectComposer`) | heavy on mid-range phones; it can come back later as a quality setting |
| The AI guide (`api/chat.js`, `askAI` in `js/app.js`) | it calls Gemini with an open, unauthenticated proxy. Naksha's assistant goes through our API and Bedrock (CLAUDE.md). Do not copy any part of it |
| Three.js from unpkg (`index.html` import map), `start.bat` | install `three` from npm and bundle it; no third-party CDN at run time |
| Google Fonts links | bundle fonts with the app |

## Checks before calling the viewer done

- Both fixtures (`fixtures/plan_2bhk.json`, `fixtures/plan_g1_villa.json`) and a compiled model plan render with every door and window where `offset` puts them, including on walls drawn backwards.
- Clicking a finding highlights exactly its `element_ids`; an unknown id is ignored, not an error.
- "Sample plan" shows for fixture data.
- The 2D and 3D views agree for every room and opening on both fixtures.
- No network request at run time other than our own API (check the browser's network tab).
- It runs at a usable frame rate on a mid-range Android phone, and respects `prefers-reduced-motion` for camera moves.

## Open questions

- Storey height: plan_json has none. The display constants above are enough for the prototype; real heights need a contract change.
- `glb_url` export (server-side glTF for sharing or AR): not needed for the prototype; decide later who owns it.
- Furniture in designs: not in plan_json; a later contract change if wanted.
- Column `size` orientation: the schema says `[a, b]` with both positive but not which runs along x. Every column today is `[0.23, 0.38]`. Needs a line in CONTRACT.md (Dhruv).
