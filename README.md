# [boulderme.sh](https://boulderme.sh) — making 3D models of boulders

Upload photos or a video, or take them with the capture apps (Android and iPhone: [Phone apps](#phone-apps)) →
reconstruct a mesh ([COLMAP](https://github.com/colmap/colmap) + [OpenMVS](https://github.com/cdcseacave/openMVS)) → view it in the browser.
Import climbs from Mountain Project / climbing-history.org / OpenBeta (or note Kaya links), put them on a map, link meshes to
the problems on them, and try **rough photogrammetry from publicly available photos**
of a boulder (source-page photos, beta video frames).

<!-- contents: made by backend/flow.py from the headings; python3 backend/flow.py --write -->
<details open><summary>Contents</summary>

- [How it fits together](#how-it-fits-together)
- [Run it (no dependencies beyond Python 3.10+)](#run-it-no-dependencies-beyond-python-310)
- [Climb metadata — what each source gives you](#climb-metadata--what-each-source-gives-you)
  - [CLI](#cli)
- [Linking meshes to climbs](#linking-meshes-to-climbs)
- [Harvest → rough photogrammetry](#harvest--rough-photogrammetry)
- [Mesh a whole area](#mesh-a-whole-area)
- [A boulder's own mesh](#a-boulders-own-mesh)
- [Beta: hold detection](#beta-hold-detection)
  - [Climbs' lines](#climbs-lines)
  - [Climbers' bodies](#climbers-bodies)
  - [A climb's holds, to print or machine](#a-climbs-holds-to-print-or-machine)
- [How big a boulder is](#how-big-a-boulder-is)
- [Real photogrammetry](#real-photogrammetry)
- [Phone apps](#phone-apps)
- [Gyms](#gyms)
  - [A climb from the rock, set in a gym](#a-climb-from-the-rock-set-in-a-gym)
- [Drone flights](#drone-flights)
- [Areas from GPS](#areas-from-gps)
- [Run it as a service](#run-it-as-a-service)
- [Putting it on the public internet](#putting-it-on-the-public-internet)
- [The admin page](#the-admin-page)
- [Running reconstructions elsewhere](#running-reconstructions-elsewhere)
- [Volunteers fetching YouTube videos](#volunteers-fetching-youtube-videos)
- [Approving volunteers and machines](#approving-volunteers-and-machines)
- [Layout](#layout)
- [API](#api)
- [Development](#development)
- [Known gaps](#known-gaps)
- [Credits](#credits)
- [Licence](#licence)

</details>
<!-- /contents -->

## How it fits together

Each larger step, the models it runs, what it hands on to, and what starts it: buttons on the admin page or the
site, and what starts it again by itself, when. Made from `backend/flow.py`, which `tests/test_flow.py` checks
against the code (every function, button, action and machine task it names, and every module that loads a model).

<!-- flow: made by backend/flow.py from its STEPS; edit there, then: python3 backend/flow.py --write -->

<a name="flow-summary"></a>

In short (a step's box links to its stage below):

```mermaid
flowchart TB
  subgraph st_in["Photos and videos in"]
    intake["Harvest and uploads"]
    filter["Off-topic filter"]
  end
  subgraph st_place["Placing the photos"]
    masks["People masks"]
    features["Features and matching"]
    mapping["Placing (mapping)"]
    join["Joining split models"]
  end
  subgraph st_mesh["Making the mesh"]
    dense["Depth maps and mesh"]
    texture["Texture (first)"]
    lost["Lost-surface check"]
    cleanup["Cleanup (stray pieces)"]
  end
  subgraph st_measure["Measuring it"]
    scale["Size (scale)"]
    facing["Facing (heading, skyline)"]
    climbers["Climbers' size factors"]
  end
  subgraph st_view["What the viewer loads"]
    retexture["Texture again"]
    repack["Textures packed tighter"]
    copies["Viewing copies"]
    bake["Baked copies"]
    tiles["Tiles"]
    thumb["Picture"]
    bowl["Backdrop"]
    sun["Sun and shade"]
    relit["Photos' own light taken out (Sun's Relit)"]
    splat["Scenery splats (captures' walks)"]
  end
  subgraph st_beta["Beta and climbers"]
    beta["Beta (who climbed, where they held)"]
    lines["Goes and climbs' lines"]
    bodies["Climbers' bodies"]
    effort["Muscles (effort)"]
    crop["Climber crop of uploaded videos"]
    holdkit["Holds to print or machine"]
  end
  subgraph st_gym["Gyms"]
    gymlook["Gym look-over (walls and holds)"]
    boardlook["Board look-up"]
    boardholds["Board holds identified"]
    shapes["Hold shapes across gyms"]
    replica["A climb set in a gym (replica)"]
    makers["Hold makers' catalogue"]
    detail["Hold close-up detail"]
  end
  intake --> filter
  intake --> splat
  filter --> masks
  masks --> features
  masks --> splat
  features --> mapping
  mapping --> join
  mapping --> dense
  join --> dense
  dense --> texture
  texture --> lost
  texture --> cleanup
  texture --> scale
  texture --> copies
  texture --> beta
  texture --> splat
  lost --> cleanup
  cleanup --> copies
  cleanup --> bowl
  cleanup --> gymlook
  scale --> facing
  scale --> retexture
  scale --> climbers
  retexture --> repack
  repack --> copies
  copies --> bake
  copies --> tiles
  copies --> thumb
  copies --> lines
  bake --> relit
  tiles --> relit
  beta --> lines
  beta --> scale
  beta --> crop
  beta --> replica
  beta --> holdkit
  lines --> bodies
  bodies --> effort
  gymlook --> boardlook
  gymlook --> shapes
  gymlook --> detail
  gymlook --> replica
  boardlook --> boardholds
  boardholds --> replica
  boardholds --> detail
  shapes --> makers
  detail --> gymlook
  click intake href "https://github.com/tom-f-oconnell/bouldermesh#stage-in" "Harvest and uploads: its models and what starts it" _top
  click filter href "https://github.com/tom-f-oconnell/bouldermesh#stage-in" "Off-topic filter: its models and what starts it" _top
  click masks href "https://github.com/tom-f-oconnell/bouldermesh#stage-place" "People masks: its models and what starts it" _top
  click features href "https://github.com/tom-f-oconnell/bouldermesh#stage-place" "Features and matching: its models and what starts it" _top
  click mapping href "https://github.com/tom-f-oconnell/bouldermesh#stage-place" "Placing (mapping): its models and what starts it" _top
  click join href "https://github.com/tom-f-oconnell/bouldermesh#stage-place" "Joining split models: its models and what starts it" _top
  click dense href "https://github.com/tom-f-oconnell/bouldermesh#stage-mesh" "Depth maps and mesh: its models and what starts it" _top
  click texture href "https://github.com/tom-f-oconnell/bouldermesh#stage-mesh" "Texture (first): its models and what starts it" _top
  click lost href "https://github.com/tom-f-oconnell/bouldermesh#stage-mesh" "Lost-surface check: its models and what starts it" _top
  click cleanup href "https://github.com/tom-f-oconnell/bouldermesh#stage-mesh" "Cleanup (stray pieces): its models and what starts it" _top
  click scale href "https://github.com/tom-f-oconnell/bouldermesh#stage-measure" "Size (scale): its models and what starts it" _top
  click facing href "https://github.com/tom-f-oconnell/bouldermesh#stage-measure" "Facing (heading, skyline): its models and what starts it" _top
  click climbers href "https://github.com/tom-f-oconnell/bouldermesh#stage-measure" "Climbers' size factors: its models and what starts it" _top
  click retexture href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Texture again: its models and what starts it" _top
  click repack href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Textures packed tighter: its models and what starts it" _top
  click copies href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Viewing copies: its models and what starts it" _top
  click bake href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Baked copies: its models and what starts it" _top
  click tiles href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Tiles: its models and what starts it" _top
  click thumb href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Picture: its models and what starts it" _top
  click bowl href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Backdrop: its models and what starts it" _top
  click sun href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Sun and shade: its models and what starts it" _top
  click relit href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Photos' own light taken out (Sun's Relit): its models and what starts it" _top
  click splat href "https://github.com/tom-f-oconnell/bouldermesh#stage-view" "Scenery splats (captures' walks): its models and what starts it" _top
  click beta href "https://github.com/tom-f-oconnell/bouldermesh#stage-beta" "Beta (who climbed, where they held): its models and what starts it" _top
  click lines href "https://github.com/tom-f-oconnell/bouldermesh#stage-beta" "Goes and climbs' lines: its models and what starts it" _top
  click bodies href "https://github.com/tom-f-oconnell/bouldermesh#stage-beta" "Climbers' bodies: its models and what starts it" _top
  click effort href "https://github.com/tom-f-oconnell/bouldermesh#stage-beta" "Muscles (effort): its models and what starts it" _top
  click crop href "https://github.com/tom-f-oconnell/bouldermesh#stage-beta" "Climber crop of uploaded videos: its models and what starts it" _top
  click holdkit href "https://github.com/tom-f-oconnell/bouldermesh#stage-beta" "Holds to print or machine: its models and what starts it" _top
  click gymlook href "https://github.com/tom-f-oconnell/bouldermesh#stage-gym" "Gym look-over (walls and holds): its models and what starts it" _top
  click boardlook href "https://github.com/tom-f-oconnell/bouldermesh#stage-gym" "Board look-up: its models and what starts it" _top
  click boardholds href "https://github.com/tom-f-oconnell/bouldermesh#stage-gym" "Board holds identified: its models and what starts it" _top
  click shapes href "https://github.com/tom-f-oconnell/bouldermesh#stage-gym" "Hold shapes across gyms: its models and what starts it" _top
  click replica href "https://github.com/tom-f-oconnell/bouldermesh#stage-gym" "A climb set in a gym (replica): its models and what starts it" _top
  click makers href "https://github.com/tom-f-oconnell/bouldermesh#stage-gym" "Hold makers' catalogue: its models and what starts it" _top
  click detail href "https://github.com/tom-f-oconnell/bouldermesh#stage-gym" "Hold close-up detail: its models and what starts it" _top
```

Stages: [Photos and videos in](#stage-in) · [Placing the photos](#stage-place) · [Making the mesh](#stage-mesh) · [Measuring it](#stage-measure) · [What the viewer loads](#stage-view) · [Beta and climbers](#stage-beta) · [Gyms](#stage-gym)

Each stage: first its steps with their models inside (purple: learned models; grey boxes: tools and checks without one; dashed: other stages' steps), the arrows inside a step the order its models run in ("else": only where the one before fell short); then what starts each step (blue: buttons and settings, on the admin page or the site; grey: what starts it again, dashed, with when).

<a name="stage-in"></a>

**Photos and videos in** · [↑ back to the summary](#flow-summary)

```mermaid
---
config:
  layout: elk
  flowchart:
    wrappingWidth: 260
---
flowchart TB
  subgraph intake["`Harvest and uploads
_server_`"]
    intake_m0["ffmpeg (frames by shot)"]
  end
  subgraph filter["`Off-topic filter
_server or machine_`"]
    filter_m0["1. title cards: flat frames (no model)"]
    filter_m1(["2. CLIP ViT-B/32 (LAION-2B): a boulder at all?"])
    filter_m2["3. same rock: SIFT + RANSAC against the climb's own photos (OpenCV)"]
    filter_m0 --> filter_m1
    filter_m1 --> filter_m2
  end
  masks["People masks (Placing the photos)"]
  splat["Scenery splats (captures' walks) (What the viewer loads)"]
  intake --> filter
  intake --> splat
  filter --> masks
  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030
  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a
  classDef away fill:none,stroke:#888,stroke-dasharray:4 3
  class filter_m1 ml
  class intake_m0,filter_m0,filter_m2 tool
  class masks,splat away
```

```mermaid
flowchart LR
  intake["Harvest and uploads"]
  intake_b0(["Rebuild / Rebuild to try it · site"]) --> intake
  intake_b1(["Rebuild changed / Rebuild all (an area) · site"]) --> intake
  intake_a0{{"an area's climbs harvested"}} -.->|"as the area's queue gets to it"| intake
  intake_a1{{"photos or a video uploaded"}} -.->|"at once"| intake
  filter["Off-topic filter"]
  filter_a0{{"photos not yet checked"}} -.->|"every 15 min"| filter
  filter_a1{{"before meshing"}} -.->|"at once"| filter
  intake ==> filter
  classDef button fill:#dfeefa,stroke:#3a7bbf,color:#0d2238
  classDef event fill:#f2f2f2,stroke:#888,color:#1a1a1a
  class intake_b0,intake_b1 button
  class intake_a0,intake_a1,filter_a0,filter_a1 event
```

<a name="stage-place"></a>

**Placing the photos** · [↑ back to the summary](#flow-summary)

```mermaid
---
config:
  layout: elk
  flowchart:
    wrappingWidth: 260
---
flowchart TB
  subgraph masks["`People masks
_server or machine (with meshing)_`"]
    masks_m0(["DeepLabV3 MobileNetV3 (people)"])
  end
  subgraph features["`Features and matching
_server or machine (with meshing)_`"]
    features_m0["COLMAP SIFT (GPU or CPU)"]
    features_m1["COLMAP matcher (all pairs, or near pairs)"]
    features_m0 --> features_m1
  end
  subgraph mapping["`Placing (mapping)
_server or machine (with meshing)_`"]
    mapping_m0["COLMAP global / incremental mapper"]
    mapping_m1(["VGGT-1B (where COLMAP places too few)"])
    mapping_m0 -->|"else"| mapping_m1
  end
  subgraph join["`Joining split models
_server or machine (with meshing)_`"]
    join_m0["COLMAP model_merger (models that share photos)"]
    join_m1(["ALIKED features + LightGlue matcher (tied across the gap)"])
    join_m0 -->|"else"| join_m1
  end
  filter["Off-topic filter (Photos and videos in)"]
  dense["Depth maps and mesh (Making the mesh)"]
  splat["Scenery splats (captures' walks) (What the viewer loads)"]
  filter --> masks
  masks --> features
  masks --> splat
  features --> mapping
  mapping --> join
  mapping --> dense
  join --> dense
  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030
  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a
  classDef away fill:none,stroke:#888,stroke-dasharray:4 3
  class masks_m0,mapping_m1,join_m1 ml
  class features_m0,features_m1,mapping_m0,join_m0 tool
  class dense,filter,splat away
```

```mermaid
flowchart LR
  masks["People masks"]
  features["Features and matching"]
  mapping["Placing (mapping)"]
  mapping_b0(["Remake a tier (pipeline, fallback, vggt, collapsed, new data...) · admin"]) --> mapping
  mapping_a0{{"new photos of a meshed boulder"}} -.->|"at its next mesh: added to the kept model"| mapping
  mapping_a1{{"a mesh made under older rules"}} -.->|"areas remake it"| mapping
  mapping_a2{{"PIPELINE_VERSION raised"}} -.->|"its tier, by the button"| mapping
  join["Joining split models"]
  join_a0{{"a mesh whose photos split into models that could join"}} -.->|"the split tier, by the button"| join
  masks ==> features
  features ==> mapping
  mapping ==> join
  classDef button fill:#dfeefa,stroke:#3a7bbf,color:#0d2238
  classDef event fill:#f2f2f2,stroke:#888,color:#1a1a1a
  class mapping_b0 button
  class mapping_a0,mapping_a1,mapping_a2,join_a0 event
```

<a name="stage-mesh"></a>

**Making the mesh** · [↑ back to the summary](#flow-summary)

```mermaid
---
config:
  layout: elk
  flowchart:
    wrappingWidth: 260
---
flowchart TB
  subgraph dense["`Depth maps and mesh
_server or machine_`"]
    dense_m0["OpenMVS DensifyPointCloud"]
    dense_m1["OpenMVS ReconstructMesh"]
    dense_m0 --> dense_m1
  end
  subgraph texture["`Texture (first)
_server or machine_`"]
    texture_m0(["limbs: RTMPose-m (Halpe26, with feet)"])
    texture_m1(["text: RapidOCR PP-OCRv3 detector"])
    texture_m2(["sky: SegFormer-b0 (ADE20K)"])
    texture_m3["bars: blurred or black sides (no model)"]
    texture_m4["OpenMVS TextureMesh"]
    texture_m0 --> texture_m1
    texture_m1 --> texture_m2
    texture_m2 --> texture_m3
    texture_m3 --> texture_m4
  end
  lost["`Lost-surface check
_server_`"]
  cleanup["`Cleanup (stray pieces)
_server, or machine when too big_`"]
  mapping["Placing (mapping) (Placing the photos)"]
  join["Joining split models (Placing the photos)"]
  scale["Size (scale) (Measuring it)"]
  copies["Viewing copies (What the viewer loads)"]
  bowl["Backdrop (What the viewer loads)"]
  splat["Scenery splats (captures' walks) (What the viewer loads)"]
  beta["Beta (who climbed, where they held) (Beta and climbers)"]
  gymlook["Gym look-over (walls and holds) (Gyms)"]
  mapping --> dense
  join --> dense
  dense --> texture
  texture --> lost
  texture --> cleanup
  texture --> scale
  texture --> copies
  texture --> beta
  texture --> splat
  lost --> cleanup
  cleanup --> copies
  cleanup --> bowl
  cleanup --> gymlook
  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030
  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a
  classDef away fill:none,stroke:#888,stroke-dasharray:4 3
  class texture_m0,texture_m1,texture_m2 ml
  class dense_m0,dense_m1,texture_m3,texture_m4 tool
  class beta,bowl,copies,gymlook,join,mapping,scale,splat away
```

```mermaid
flowchart LR
  dense["Depth maps and mesh"]
  texture["Texture (first)"]
  lost["Lost-surface check"]
  lost_a0{{"a new mesh of a boulder that had one"}} -.->|"as it's made: too much lost keeps the older"| lost
  cleanup["Cleanup (stray pieces)"]
  cleanup_b0(["Hand edits of the mesh (site) · site"]) --> cleanup
  cleanup_a0{{"a mesh not cleaned yet"}} -.->|"at start"| cleanup
  dense ==> texture
  texture ==> lost
  texture ==> cleanup
  lost ==> cleanup
  classDef button fill:#dfeefa,stroke:#3a7bbf,color:#0d2238
  classDef event fill:#f2f2f2,stroke:#888,color:#1a1a1a
  class cleanup_b0 button
  class lost_a0,cleanup_a0 event
```

<a name="stage-measure"></a>

**Measuring it** · [↑ back to the summary](#flow-summary)

```mermaid
---
config:
  layout: elk
  flowchart:
    wrappingWidth: 260
---
flowchart TB
  subgraph scale["`Size (scale)
_server or machine_`"]
    scale_m0(["YOLOX-m person detector"])
    scale_m1(["RTMPose-m (Halpe26, with feet)"])
    scale_m2(["Faster R-CNN ResNet50 (bottles)"])
    scale_m0 --> scale_m1
  end
  subgraph facing["`Facing (heading, skyline)
_server_`"]
    facing_m0(["SegFormer-b0 (ADE20K)"])
  end
  climbers["`Climbers' size factors
_server_`"]
  texture["Texture (first) (Making the mesh)"]
  retexture["Texture again (What the viewer loads)"]
  beta["Beta (who climbed, where they held) (Beta and climbers)"]
  texture --> scale
  scale --> facing
  scale --> retexture
  scale --> climbers
  beta --> scale
  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030
  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a
  classDef away fill:none,stroke:#888,stroke-dasharray:4 3
  class scale_m0,scale_m1,scale_m2,facing_m0 ml
  class beta,retexture,texture away
```

```mermaid
flowchart LR
  scale["Size (scale)"]
  scale_b0(["Find again (size) · site"]) --> scale
  scale_a0{{"a new mesh"}} -.->|"after meshing"| scale
  scale_a1{{"beta found (climbers' reach)"}} -.->|"after its beta"| scale
  facing["Facing (heading, skyline)"]
  facing_a0{{"a new mesh"}} -.->|"after meshing"| facing
  facing_a1{{"skyline.VERSION raised"}} -.->|"the skyline queue, at start"| facing
  climbers["Climbers' size factors"]
  climbers_a0{{"a size found"}} -.->|"at once"| climbers
  scale ==> facing
  scale ==> climbers
  classDef button fill:#dfeefa,stroke:#3a7bbf,color:#0d2238
  classDef event fill:#f2f2f2,stroke:#888,color:#1a1a1a
  class scale_b0 button
  class scale_a0,scale_a1,facing_a0,facing_a1,climbers_a0 event
```

<a name="stage-view"></a>

**What the viewer loads** · [↑ back to the summary](#flow-summary)

```mermaid
---
config:
  layout: elk
  flowchart:
    wrappingWidth: 260
---
flowchart TB
  subgraph retexture["`Texture again
_machine (or server)_`"]
    retexture_m0(["limbs: RTMPose-m (Halpe26, with feet)"])
    retexture_m1(["text: RapidOCR PP-OCRv3 detector"])
    retexture_m2(["sky: SegFormer-b0 (ADE20K)"])
    retexture_m3["bars: blurred or black sides (no model)"]
    retexture_m4["OpenMVS TextureMesh"]
    retexture_m0 --> retexture_m1
    retexture_m1 --> retexture_m2
    retexture_m2 --> retexture_m3
    retexture_m3 --> retexture_m4
  end
  subgraph repack["`Textures packed tighter
_machine_`"]
    repack_m0["xatlas"]
  end
  subgraph copies["`Viewing copies
_machine (or server)_`"]
    copies_m0["meshoptimizer (glbpack.mjs)"]
  end
  bake["`Baked copies
_machine_`"]
  tiles["`Tiles
_machine_`"]
  subgraph thumb["`Picture
_server or machine_`"]
    thumb_m0["the site's own viewer, in Chromium (playwright)"]
  end
  bowl["`Backdrop
_server or machine_`"]
  sun["`Sun and shade
_server_`"]
  subgraph relit["`Photos' own light taken out (Sun's Relit)
_machine_`"]
    relit_m0["the mesh drawn from a few views: its photos' cameras, and rings round it (torch, no OpenGL)"]
    relit_m1(["Marigold-IID-Lighting: the light each view's surface is in"])
    relit_m2["shadows' edges from the views' own steps, the light's colour, and the views merged per texel"]
    relit_m0 --> relit_m1
    relit_m1 --> relit_m2
  end
  subgraph splat["`Scenery splats (captures' walks)
_machine_`"]
    splat_m0["walk frames tied to the mesh's cameras (phone tracking)"]
    splat_m1(["walk frames' people masks: DeepLabV3 MobileNetV3 (the photos have theirs)"])
    splat_m2["the scenery alone: its frames placed by their own features (COLMAP's SIFT and bundle adjustment)"]
    splat_m3["gsplat (Gaussian splats)"]
    splat_m0 --> splat_m1
    splat_m1 --> splat_m2
    splat_m2 --> splat_m3
  end
  intake["Harvest and uploads (Photos and videos in)"]
  masks["People masks (Placing the photos)"]
  texture["Texture (first) (Making the mesh)"]
  cleanup["Cleanup (stray pieces) (Making the mesh)"]
  scale["Size (scale) (Measuring it)"]
  lines["Goes and climbs' lines (Beta and climbers)"]
  intake --> splat
  masks --> splat
  texture --> copies
  texture --> splat
  cleanup --> copies
  cleanup --> bowl
  scale --> retexture
  retexture --> repack
  repack --> copies
  copies --> bake
  copies --> tiles
  copies --> thumb
  copies --> lines
  bake --> relit
  tiles --> relit
  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030
  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a
  classDef away fill:none,stroke:#888,stroke-dasharray:4 3
  class retexture_m0,retexture_m1,retexture_m2,relit_m1,splat_m1 ml
  class retexture_m3,retexture_m4,repack_m0,copies_m0,thumb_m0,relit_m0,relit_m2,splat_m0,splat_m2,splat_m3 tool
  class cleanup,intake,lines,masks,scale,texture away
```

```mermaid
flowchart LR
  retexture["Texture again"]
  retexture_b0(["Texture again (ids) · admin"]) --> retexture
  retexture_b1(["Texture again the black-patched · admin"]) --> retexture
  retexture_b2(["Drop: stops a queued one · admin"]) --> retexture
  retexture_a0{{"limbmask.VERSION raised and masks would grow"}} -.->|"at start, low; only if its texture would change"| retexture
  retexture_a1{{"barmask.VERSION raised and bars seen"}} -.->|"at start, low; only if its texture would change"| retexture
  retexture_a2{{"TEXTURE_VERSION raised"}} -.->|"the texture tier, by the button"| retexture
  retexture_a3{{"left untextured"}} -.->|"at start"| retexture
  repack["Textures packed tighter"]
  repack_b0(["Pack textures tighter · admin"]) --> repack
  repack_a0{{"a new or retextured mesh of viewer.repack_faces faces or more"}} -.->|"at once"| repack
  repack_a1{{"one not packed yet"}} -.->|"2 min after start"| repack
  copies["Viewing copies"]
  copies_a0{{"a new mesh, retexture or repack"}} -.->|"at once (new mesh first)"| copies
  copies_a1{{"no room for it here"}} -.->|"15 min later"| copies
  bake["Baked copies"]
  bake_a0{{"copies made"}} -.->|"at once"| bake
  bake_a1{{"copybake.BAKE raised"}} -.->|"4 min after start"| bake
  tiles["Tiles"]
  tiles_a0{{"copies made or textures repacked"}} -.->|"at once"| tiles
  tiles_a1{{"tiles.TILES raised"}} -.->|"5 min after start"| tiles
  thumb["Picture"]
  thumb_b0(["Use this view / Automatic view · site"]) --> thumb
  thumb_a0{{"listed without one, once copies are made"}} -.->|"at once; a failure hourly"| thumb
  thumb_a1{{"thumbs.VERSION raised"}} -.->|"as listed"| thumb
  bowl["Backdrop"]
  bowl_a0{{"a new mesh"}} -.->|"soon"| bowl
  bowl_a1{{"bowl.VERSION raised"}} -.->|"3 min after start"| bowl
  sun["Sun and shade"]
  sun_b0(["Sun (the viewer's Mesh setting) · site"]) --> sun
  sun_a0{{"Sun chosen for a mesh whose light copy or cleanup has changed since"}} -.->|"at once"| sun
  relit["Photos' own light taken out (Sun's Relit)"]
  relit_b0(["Sun offers Relit to nobody, editors or everybody · admin"]) --> relit
  relit_a0{{"Relit chosen in the viewer's Sun for a mesh with none, or whose file, tiles, baked copies or hidden pieces have changed since"}} -.->|"at once"| relit
  splat["Scenery splats (captures' walks)"]
  splat_a0{{"a capture with a scenery walk"}} -.->|"after meshing"| splat
  splat_a1{{"asked for a mesh (admin action scenery-fit)"}} -.->|"ahead of the queue"| splat
  retexture ==> repack
  repack ==> copies
  copies ==> bake
  copies ==> tiles
  copies ==> thumb
  bake ==> relit
  tiles ==> relit
  classDef button fill:#dfeefa,stroke:#3a7bbf,color:#0d2238
  classDef event fill:#f2f2f2,stroke:#888,color:#1a1a1a
  class retexture_b0,retexture_b1,retexture_b2,repack_b0,thumb_b0,sun_b0,relit_b0 button
  class retexture_a0,retexture_a1,retexture_a2,retexture_a3,repack_a0,repack_a1,copies_a0,copies_a1,bake_a0,bake_a1,tiles_a0,tiles_a1,thumb_a0,thumb_a1,bowl_a0,bowl_a1,sun_a0,relit_a0,splat_a0,splat_a1 event
```

<a name="stage-beta"></a>

**Beta and climbers** · [↑ back to the summary](#flow-summary)

```mermaid
---
config:
  layout: elk
  flowchart:
    wrappingWidth: 260
---
flowchart TB
  subgraph beta["`Beta (who climbed, where they held)
_server or machine_`"]
    beta_m0(["YOLOX-m person detector"])
    beta_m1(["RTMPose-m (Halpe26, with feet)"])
    beta_m2(["RTMDet-nano hand + RTMPose hand (close-ups)"])
    beta_m3["ORB matching of frames to the placed ones (OpenCV)"]
    beta_m0 --> beta_m1
    beta_m1 --> beta_m2
    beta_m2 --> beta_m3
  end
  lines["`Goes and climbs' lines
_server_`"]
  subgraph bodies["`Climbers' bodies
_machine_`"]
    bodies_m0(["SAM 3D Body (DINOv3-H+ backbone), every frame on the GPU"])
    bodies_m1(["MHR body model (SAM 3D Body's output)"])
    bodies_m2["the solve on the CPU: cameras (solvePnP), hands, feet, grips"]
    bodies_m0 --> bodies_m2
    bodies_m1 --> bodies_m2
  end
  effort["`Muscles (effort)
_server_`"]
  crop["`Climber crop of uploaded videos
_server_`"]
  subgraph holdkit["`Holds to print or machine
_server_`"]
    holdkit_m0["the walls its holds' backs are cut for"]
    holdkit_m1["each hold a closed solid, with its bolt's and screws' holes"]
    holdkit_m0 --> holdkit_m1
  end
  texture["Texture (first) (Making the mesh)"]
  scale["Size (scale) (Measuring it)"]
  copies["Viewing copies (What the viewer loads)"]
  replica["A climb set in a gym (replica) (Gyms)"]
  texture --> beta
  copies --> lines
  beta --> lines
  beta --> scale
  beta --> crop
  beta --> replica
  beta --> holdkit
  lines --> bodies
  bodies --> effort
  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030
  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a
  classDef away fill:none,stroke:#888,stroke-dasharray:4 3
  class beta_m0,beta_m1,beta_m2,bodies_m0,bodies_m1 ml
  class beta_m3,bodies_m2,holdkit_m0,holdkit_m1 tool
  class copies,replica,scale,texture away
```

```mermaid
flowchart LR
  beta["Beta (who climbed, where they held)"]
  beta_b0(["Find beta / Find again (viewer) · site"]) --> beta
  beta_b1(["Find beta in all meshes not done · admin"]) --> beta
  beta_b2(["Find beta in all (owner's Jobs) · site"]) --> beta
  beta_a0{{"a new mesh, with beta.auto on"}} -.->|"after meshing"| beta
  beta_a1{{"beta.WHO_VERSION raised, or its code changed with beta.again_old on"}} -.->|"a few meshes every 2 min"| beta
  beta_a2{{"videos back from volunteers"}} -.->|"at once"| beta
  lines["Goes and climbs' lines"]
  lines_b0(["Draw or hide a climb's line (viewer) · site"]) --> lines
  lines_a0{{"beta found"}} -.->|"at once"| lines
  lines_a1{{"its key changed (versions, scale, drawn lines)"}} -.->|"when the viewer asks"| lines
  lines_a2{{"no room for the mesh"}} -.->|"2.5, 10, 30, 60 min, and when copies are made"| lines
  bodies["Climbers' bodies"]
  bodies_b0(["Bodies for every shown go · admin"]) --> bodies
  bodies_b1(["Bodies for every shown go (owner's Jobs) · site"]) --> bodies
  bodies_b2(["Make old bodies again (setting) · admin"]) --> bodies
  bodies_a0{{"lines made"}} -.->|"at once"| bodies
  bodies_a1{{"a go's poses re-found"}} -.->|"at once"| bodies
  bodies_a2{{"its code changed with bodies.again_old on"}} -.->|"hourly scan"| bodies
  bodies_a3{{"full-size clips arrived"}} -.->|"at once (waits up to 8 h for them)"| bodies
  effort["Muscles (effort)"]
  effort_b0(["Muscles (viewer) · site"]) --> effort
  crop["Climber crop of uploaded videos"]
  crop_a0{{"an uploaded video's beta"}} -.->|"the streams' poll"| crop
  holdkit["Holds to print or machine"]
  holdkit_b0(["Make holds… (a mesh's list of beta) · site"]) --> holdkit
  beta ==> lines
  beta ==> crop
  beta ==> holdkit
  lines ==> bodies
  bodies ==> effort
  classDef button fill:#dfeefa,stroke:#3a7bbf,color:#0d2238
  classDef event fill:#f2f2f2,stroke:#888,color:#1a1a1a
  class beta_b0,beta_b1,beta_b2,lines_b0,bodies_b0,bodies_b1,bodies_b2,effort_b0,holdkit_b0 button
  class beta_a0,beta_a1,beta_a2,lines_a0,lines_a1,lines_a2,bodies_a0,bodies_a1,bodies_a2,bodies_a3,crop_a0 event
```

<a name="stage-gym"></a>

**Gyms** · [↑ back to the summary](#flow-summary)

```mermaid
---
config:
  layout: elk
  flowchart:
    wrappingWidth: 260
---
flowchart TB
  subgraph gymlook["`Gym look-over (walls and holds)
_server (gyms' thread), or machine when too big_`"]
    gymlook_m0["panels: the wall's flat planes"]
    gymlook_m1["holds: what stands out from a panel"]
    gymlook_m2["T-nuts and holds' bolt holes, in the photos"]
    gymlook_m3["library: each hold matched to the gym's known ones, its model made from every sighting"]
    gymlook_m0 --> gymlook_m1
    gymlook_m1 --> gymlook_m2
    gymlook_m1 --> gymlook_m3
  end
  subgraph boardlook["`Board look-up
_server (gyms' thread)_`"]
    boardlook_m0["photos lined up with the boards' layouts (holds as spots, a lattice fitted)"]
  end
  boardholds["`Board holds identified
_server (gyms' thread)_`"]
  shapes["`Hold shapes across gyms
_server (gyms' thread)_`"]
  subgraph replica["`A climb set in a gym (replica)
_server_`"]
    replica_m0["what a hand gets from each hold (rock and gym)"]
    replica_m1["plan: which gym hold where, turned how (T-nuts if asked)"]
    replica_m0 --> replica_m1
  end
  subgraph makers["`Hold makers' catalogue
_server or machine_`"]
    makers_m0(["DINOv2 ViT-S/14"])
  end
  subgraph detail["`Hold close-up detail
_machine_`"]
    detail_m0(["RTMDet-nano hand + RTMPose hand"])
    detail_m1(["DeepLabV3 MobileNetV3 (people)"])
    detail_m2["OpenMVS"]
    detail_m0 --> detail_m2
    detail_m1 --> detail_m2
  end
  cleanup["Cleanup (stray pieces) (Making the mesh)"]
  beta["Beta (who climbed, where they held) (Beta and climbers)"]
  cleanup --> gymlook
  beta --> replica
  gymlook --> boardlook
  gymlook --> shapes
  gymlook --> detail
  gymlook --> replica
  boardlook --> boardholds
  boardholds --> replica
  boardholds --> detail
  shapes --> makers
  detail --> gymlook
  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030
  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a
  classDef away fill:none,stroke:#888,stroke-dasharray:4 3
  class makers_m0,detail_m0,detail_m1 ml
  class gymlook_m0,gymlook_m1,gymlook_m2,gymlook_m3,boardlook_m0,replica_m0,replica_m1,detail_m2 tool
  class beta,cleanup away
```

```mermaid
flowchart LR
  gymlook["Gym look-over (walls and holds)"]
  gymlook_b0(["Merge / Leave out a sighting (gym page) · gym page"]) --> gymlook
  gymlook_a0{{"a gym capture's mesh made"}} -.->|"after its cleanup"| gymlook
  gymlook_a1{{"gyms.VERSION or holdlib.VERSION raised"}} -.->|"at start"| gymlook
  gymlook_a2{{"a mesh of the gym deleted, or one it spoke for"}} -.->|"at once"| gymlook
  gymlook_a3{{"its holds meshed in full detail"}} -.->|"after that"| gymlook
  boardlook["Board look-up"]
  boardlook_b0(["Confirm / Not a board (Indoor, Boards) · site"]) --> boardlook
  boardlook_a0{{"a gym capture looked over"}} -.->|"after it"| boardlook
  boardlook_a1{{"boards.look's version raised"}} -.->|"at start"| boardlook
  boardholds["Board holds identified"]
  boardholds_a0{{"a capture confirmed as a board"}} -.->|"at once"| boardholds
  boardholds_a1{{"boardholds.VERSION raised"}} -.->|"at start"| boardholds
  shapes["Hold shapes across gyms"]
  shapes_a0{{"a library's holds changed"}} -.->|"after the gyms' other work"| shapes
  replica["A climb set in a gym (replica)"]
  replica_b0(["Set it (replica page, from a mesh card's gym button) · replica page"]) --> replica
  makers["Hold makers' catalogue"]
  makers_a0{{"gyms.maker_catalogue on"}} -.->|"daily"| makers
  detail["Hold close-up detail"]
  detail_a0{{"a board's joint mesh made"}} -.->|"after it"| detail
  gymlook ==> boardlook
  gymlook ==> shapes
  gymlook ==> detail
  gymlook ==> replica
  boardlook ==> boardholds
  boardholds ==> replica
  boardholds ==> detail
  shapes ==> makers
  detail ==> gymlook
  classDef button fill:#dfeefa,stroke:#3a7bbf,color:#0d2238
  classDef event fill:#f2f2f2,stroke:#888,color:#1a1a1a
  class gymlook_b0,boardlook_b0,replica_b0 button
  class gymlook_a0,gymlook_a1,gymlook_a2,gymlook_a3,boardlook_a0,boardlook_a1,boardholds_a0,boardholds_a1,shapes_a0,makers_a0,detail_a0 event
```

<details>
<summary><b>Everything in one diagram</b></summary>

[↑ back to the summary](#flow-summary)

```mermaid
---
config:
  layout: elk
  flowchart:
    wrappingWidth: 260
---
flowchart TB
  subgraph st_in["Photos and videos in"]
    direction TB
    subgraph intake["`Harvest and uploads
_server_`"]
      intake_m0["ffmpeg (frames by shot)"]
    end
    subgraph filter["`Off-topic filter
_server or machine_`"]
      filter_m0["1. title cards: flat frames (no model)"]
      filter_m1(["2. CLIP ViT-B/32 (LAION-2B): a boulder at all?"])
      filter_m2["3. same rock: SIFT + RANSAC against the climb's own photos (OpenCV)"]
      filter_m0 --> filter_m1
      filter_m1 --> filter_m2
    end
  end
  subgraph st_place["Placing the photos"]
    direction TB
    subgraph masks["`People masks
_server or machine (with meshing)_`"]
      masks_m0(["DeepLabV3 MobileNetV3 (people)"])
    end
    subgraph features["`Features and matching
_server or machine (with meshing)_`"]
      features_m0["COLMAP SIFT (GPU or CPU)"]
      features_m1["COLMAP matcher (all pairs, or near pairs)"]
      features_m0 --> features_m1
    end
    subgraph mapping["`Placing (mapping)
_server or machine (with meshing)_`"]
      mapping_m0["COLMAP global / incremental mapper"]
      mapping_m1(["VGGT-1B (where COLMAP places too few)"])
      mapping_m0 -->|"else"| mapping_m1
    end
    subgraph join["`Joining split models
_server or machine (with meshing)_`"]
      join_m0["COLMAP model_merger (models that share photos)"]
      join_m1(["ALIKED features + LightGlue matcher (tied across the gap)"])
      join_m0 -->|"else"| join_m1
    end
  end
  subgraph st_mesh["Making the mesh"]
    direction TB
    subgraph dense["`Depth maps and mesh
_server or machine_`"]
      dense_m0["OpenMVS DensifyPointCloud"]
      dense_m1["OpenMVS ReconstructMesh"]
      dense_m0 --> dense_m1
    end
    subgraph texture["`Texture (first)
_server or machine_`"]
      texture_m0(["limbs: RTMPose-m (Halpe26, with feet)"])
      texture_m1(["text: RapidOCR PP-OCRv3 detector"])
      texture_m2(["sky: SegFormer-b0 (ADE20K)"])
      texture_m3["bars: blurred or black sides (no model)"]
      texture_m4["OpenMVS TextureMesh"]
      texture_m0 --> texture_m1
      texture_m1 --> texture_m2
      texture_m2 --> texture_m3
      texture_m3 --> texture_m4
    end
    lost["`Lost-surface check
_server_`"]
    cleanup["`Cleanup (stray pieces)
_server, or machine when too big_`"]
  end
  subgraph st_measure["Measuring it"]
    direction TB
    subgraph scale["`Size (scale)
_server or machine_`"]
      scale_m0(["YOLOX-m person detector"])
      scale_m1(["RTMPose-m (Halpe26, with feet)"])
      scale_m2(["Faster R-CNN ResNet50 (bottles)"])
      scale_m0 --> scale_m1
    end
    subgraph facing["`Facing (heading, skyline)
_server_`"]
      facing_m0(["SegFormer-b0 (ADE20K)"])
    end
    climbers["`Climbers' size factors
_server_`"]
  end
  subgraph st_view["What the viewer loads"]
    direction TB
    subgraph retexture["`Texture again
_machine (or server)_`"]
      retexture_m0(["limbs: RTMPose-m (Halpe26, with feet)"])
      retexture_m1(["text: RapidOCR PP-OCRv3 detector"])
      retexture_m2(["sky: SegFormer-b0 (ADE20K)"])
      retexture_m3["bars: blurred or black sides (no model)"]
      retexture_m4["OpenMVS TextureMesh"]
      retexture_m0 --> retexture_m1
      retexture_m1 --> retexture_m2
      retexture_m2 --> retexture_m3
      retexture_m3 --> retexture_m4
    end
    subgraph repack["`Textures packed tighter
_machine_`"]
      repack_m0["xatlas"]
    end
    subgraph copies["`Viewing copies
_machine (or server)_`"]
      copies_m0["meshoptimizer (glbpack.mjs)"]
    end
    bake["`Baked copies
_machine_`"]
    tiles["`Tiles
_machine_`"]
    subgraph thumb["`Picture
_server or machine_`"]
      thumb_m0["the site's own viewer, in Chromium (playwright)"]
    end
    bowl["`Backdrop
_server or machine_`"]
    sun["`Sun and shade
_server_`"]
    subgraph relit["`Photos' own light taken out (Sun's Relit)
_machine_`"]
      relit_m0["the mesh drawn from a few views: its photos' cameras, and rings round it (torch, no OpenGL)"]
      relit_m1(["Marigold-IID-Lighting: the light each view's surface is in"])
      relit_m2["shadows' edges from the views' own steps, the light's colour, and the views merged per texel"]
      relit_m0 --> relit_m1
      relit_m1 --> relit_m2
    end
    subgraph splat["`Scenery splats (captures' walks)
_machine_`"]
      splat_m0["walk frames tied to the mesh's cameras (phone tracking)"]
      splat_m1(["walk frames' people masks: DeepLabV3 MobileNetV3 (the photos have theirs)"])
      splat_m2["the scenery alone: its frames placed by their own features (COLMAP's SIFT and bundle adjustment)"]
      splat_m3["gsplat (Gaussian splats)"]
      splat_m0 --> splat_m1
      splat_m1 --> splat_m2
      splat_m2 --> splat_m3
    end
  end
  subgraph st_beta["Beta and climbers"]
    direction TB
    subgraph beta["`Beta (who climbed, where they held)
_server or machine_`"]
      beta_m0(["YOLOX-m person detector"])
      beta_m1(["RTMPose-m (Halpe26, with feet)"])
      beta_m2(["RTMDet-nano hand + RTMPose hand (close-ups)"])
      beta_m3["ORB matching of frames to the placed ones (OpenCV)"]
      beta_m0 --> beta_m1
      beta_m1 --> beta_m2
      beta_m2 --> beta_m3
    end
    lines["`Goes and climbs' lines
_server_`"]
    subgraph bodies["`Climbers' bodies
_machine_`"]
      bodies_m0(["SAM 3D Body (DINOv3-H+ backbone), every frame on the GPU"])
      bodies_m1(["MHR body model (SAM 3D Body's output)"])
      bodies_m2["the solve on the CPU: cameras (solvePnP), hands, feet, grips"]
      bodies_m0 --> bodies_m2
      bodies_m1 --> bodies_m2
    end
    effort["`Muscles (effort)
_server_`"]
    crop["`Climber crop of uploaded videos
_server_`"]
    subgraph holdkit["`Holds to print or machine
_server_`"]
      holdkit_m0["the walls its holds' backs are cut for"]
      holdkit_m1["each hold a closed solid, with its bolt's and screws' holes"]
      holdkit_m0 --> holdkit_m1
    end
  end
  subgraph st_gym["Gyms"]
    direction TB
    subgraph gymlook["`Gym look-over (walls and holds)
_server (gyms' thread), or machine when too big_`"]
      gymlook_m0["panels: the wall's flat planes"]
      gymlook_m1["holds: what stands out from a panel"]
      gymlook_m2["T-nuts and holds' bolt holes, in the photos"]
      gymlook_m3["library: each hold matched to the gym's known ones, its model made from every sighting"]
      gymlook_m0 --> gymlook_m1
      gymlook_m1 --> gymlook_m2
      gymlook_m1 --> gymlook_m3
    end
    subgraph boardlook["`Board look-up
_server (gyms' thread)_`"]
      boardlook_m0["photos lined up with the boards' layouts (holds as spots, a lattice fitted)"]
    end
    boardholds["`Board holds identified
_server (gyms' thread)_`"]
    shapes["`Hold shapes across gyms
_server (gyms' thread)_`"]
    subgraph replica["`A climb set in a gym (replica)
_server_`"]
      replica_m0["what a hand gets from each hold (rock and gym)"]
      replica_m1["plan: which gym hold where, turned how (T-nuts if asked)"]
      replica_m0 --> replica_m1
    end
    subgraph makers["`Hold makers' catalogue
_server or machine_`"]
      makers_m0(["DINOv2 ViT-S/14"])
    end
    subgraph detail["`Hold close-up detail
_machine_`"]
      detail_m0(["RTMDet-nano hand + RTMPose hand"])
      detail_m1(["DeepLabV3 MobileNetV3 (people)"])
      detail_m2["OpenMVS"]
      detail_m0 --> detail_m2
      detail_m1 --> detail_m2
    end
  end
  intake --> filter
  intake --> splat
  filter --> masks
  masks --> features
  masks --> splat
  features --> mapping
  mapping --> join
  mapping --> dense
  join --> dense
  dense --> texture
  texture --> lost
  texture --> cleanup
  texture --> scale
  texture --> copies
  texture --> beta
  texture --> splat
  lost --> cleanup
  cleanup --> copies
  cleanup --> bowl
  cleanup --> gymlook
  scale --> facing
  scale --> retexture
  scale --> climbers
  retexture --> repack
  repack --> copies
  copies --> bake
  copies --> tiles
  copies --> thumb
  copies --> lines
  bake --> relit
  tiles --> relit
  beta --> lines
  beta --> scale
  beta --> crop
  beta --> replica
  beta --> holdkit
  lines --> bodies
  bodies --> effort
  gymlook --> boardlook
  gymlook --> shapes
  gymlook --> detail
  gymlook --> replica
  boardlook --> boardholds
  boardholds --> replica
  boardholds --> detail
  shapes --> makers
  detail --> gymlook
  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030
  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a
  class filter_m1,masks_m0,mapping_m1,join_m1,texture_m0,texture_m1,texture_m2,scale_m0,scale_m1,scale_m2,facing_m0,retexture_m0,retexture_m1,retexture_m2,relit_m1,splat_m1,beta_m0,beta_m1,beta_m2,bodies_m0,bodies_m1,makers_m0,detail_m0,detail_m1 ml
  class intake_m0,filter_m0,filter_m2,features_m0,features_m1,mapping_m0,join_m0,dense_m0,dense_m1,texture_m3,texture_m4,retexture_m3,retexture_m4,repack_m0,copies_m0,thumb_m0,relit_m0,relit_m2,splat_m0,splat_m2,splat_m3,beta_m3,bodies_m2,holdkit_m0,holdkit_m1,gymlook_m0,gymlook_m1,gymlook_m2,gymlook_m3,boardlook_m0,replica_m0,replica_m1,detail_m2 tool
```

</details>

Where each runs (a machine: `remote_job.py --task ...`), and what it writes:

| Step | Runs on | Writes |
|---|---|---|
| Harvest and uploads | server | `photos/ (project)`, `sources.json`, `diversity.json`, `scenery/ (a capture's walk)` |
| Off-topic filter | server or machine (`--task filter`) | `relevance.json`, `rejected/` |
| People masks | server or machine (with meshing) | `masks/<photo>.png`, `masks/people.json` |
| Features and matching | server or machine (with meshing) | `features.db.gz` |
| Placing (mapping) | server or machine (with meshing) | `cameras.json`, `reconstruction.tar.gz`, `mapper.json`, `models.json` |
| Joining split models | server or machine (with meshing) | `join.json` |
| Depth maps and mesh | server or machine | `dense-cloud.bin` |
| Texture (first) | server or machine | `mesh.glb`, `textures`, `pipeline.json`, `poses.json` |
| Lost-surface check | server | `lost-surface.json` |
| Cleanup (stray pieces) | server, or machine when too big (`--task clean`) | `cleanup.json`, `cleanup_faces.bin` |
| Size (scale) | server or machine (`--task scale`) | `scale.json`, `poses.json`, `objects.json` |
| Facing (heading, skyline) | server | `heading.json` |
| Climbers' size factors | server | `scale.json (corrected)`, `climber_factors.json (DATA)` |
| Texture again | machine (or server) (`--task texture`) | `mesh.glb`, `textures`, `texture-again.log` |
| Textures packed tighter | machine (`--task repack`) | `texrepack.json`, `grouped textures` |
| Viewing copies | machine (or server) (`--task pack`) | `packed/ full, middle, preview` |
| Baked copies | machine (`--task bake`) | `*.baked.jpg` |
| Tiles | machine (`--task tiles`) | `tiles/` |
| Picture | server or machine (`--task thumb`) | `thumb/` |
| Backdrop | server or machine (`--task bowl`) | `scene-bowl.webp`, `bowl.json` |
| Sun and shade | server | `packed/sun.bin.gz`, `packed/sun.json` |
| Photos' own light taken out (Sun's Relit) | machine (`--task delight`) | `packed/delit/ (a second picture of each texture shown, its light taken out; no texture is changed)` |
| Scenery splats (captures' walks) | machine (`--task splat`) | `scene.splat`, `scene.json` |
| Beta (who climbed, where they held) | server or machine (`--task beta`) | `beta.json`, `beta_poses.json` |
| Goes and climbs' lines | server | `lines.json` |
| Climbers' bodies | machine (`--task body`) | `body.json`, `body-<go>.json`, `sam-<go>.json.gz` |
| Muscles (effort) | server | `effort/<go>.json` |
| Climber crop of uploaded videos | server | (in its record) |
| Holds to print or machine | server | `the kit: STLs, how to make them (holdkits/<key>/)` |
| Gym look-over (walls and holds) | server (gyms' thread), or machine when too big (`--task gymlook`) | `gymholds.json`, `the gym's library and walls (gyms/<id>/)` |
| Board look-up | server (gyms' thread) | `which board a capture is (boards' records)` |
| Board holds identified | server (gyms' thread) | `the board's library (boards/<family>/)` |
| Hold shapes across gyms | server (gyms' thread) | `shapes (gyms/)` |
| A climb set in a gym (replica) | server | `the plan (gyms/<id>/replicas/)` |
| Hold makers' catalogue | server or machine (`--task makers`) | `catalog.json`, `pieces.npz` |
| Hold close-up detail | machine (`--task detail`) | `details/` |

<!-- /flow -->

## Run it (no dependencies beyond Python 3.10+)

    python3 backend/server.py          # open http://localhost:8470 (PORT=<n> to change)

Optional extras, each unlocks a feature and is detected at runtime:

| extra | gives you |
|---|---|
| `pip install pillow` ([Pillow](https://github.com/python-pillow/Pillow)) | demo-mode mesh, image de-duplication, blurry-frame rejection |
| `pip install opencv-python-headless numpy` ([OpenCV](https://github.com/opencv/opencv), [NumPy](https://github.com/numpy/numpy)) | the view-graph diversity estimate (how many photos would register); rejecting harvested photos of other rocks |
| `pip install torch torchvision` ([PyTorch](https://github.com/pytorch/pytorch), [torchvision](https://github.com/pytorch/vision)) | keeps climbers and spotters out of reconstructions (in the Docker image) |
| `pip install torch open_clip_torch` ([OpenCLIP](https://github.com/mlfoundations/open_clip)) | also rejects harvested photos that don't look like a boulder at all (350 MB model download; rarely adds much) |
| [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) + [`ffmpeg`](https://github.com/FFmpeg/FFmpeg) on PATH | frames from linked YouTube/Vimeo beta videos |
| `ffmpeg` on PATH | videos you upload to a project, turned into its photos (its 200 sharpest frames, spread over its length, less those that repeat a frame kept: a camera that didn't move, or only turned or zoomed) |
| COLMAP + OpenMVS (see Docker section) | real photogrammetry instead of demo relief meshes |
| `GOOGLE_CSE_KEY` + `GOOGLE_CSE_CX` | Google Images via the Custom Search JSON API (100 free queries/day; existing keys only, see Known gaps) |
| `FLICKR_KEY` | geotagged Flickr photos around the climb's coordinates |
| `pip install segno` ([segno](https://github.com/heuer/segno)) | QR codes of the notifications' topic on the admin page, for a phone to scan (in the Docker image) |

Set `BOULDERMESH_UA="BoulderMesh/0.2 (you@example.com)"` so the sites you fetch from can reach you.

Harvests also search DuckDuckGo images by default. That needs no key, but it's an unofficial
endpoint: if it breaks, the harvest logs that and carries on without it. `HARVEST_DDG=0` turns it
off.

Without COLMAP/OpenMVS the server runs in **demo mode**: Reconstruct produces a relief
mesh from the first photo (tagged `demo`) so every other feature can be exercised.

## Climb metadata — what each source gives you

| | Mountain Project | OpenBeta | Kaya |
|---|---|---|---|
| access | public HTML, parsed one page per import | open GraphQL API (`api.openbeta.io`), CC BY-SA data | **none** — JS-only web app, no public API, ToS forbids scraping |
| problem name / grade / FA / type | ✓ | ✓ | entered by hand, or from an export you hold (a pasted link gives only a name guessed from its last part) |
| coordinates | route-level GPS when set, else the boulder (area) GPS, with elevation | climb-level lat/lng when set, else the parent area | manual |
| boulder name | lowest area in the breadcrumb (e.g. "Big Columbia Boulder") | parent area with `isBoulder` | manual |
| photos | user photos (`…/assets/photos/climb/{id}_{size}_{ts}.jpg`; harvest takes `_large_`, ~4× `_medium_`) | user uploads, CC BY-SA | — |
| videos | the route's beta-video gallery + YouTube/Vimeo links in comments | links found in descriptions | entered by hand, or an export's video links |
| bulk | Route-Finder CSV export (`cli.py mp-csv <area_id>`, MP's own feature; area coords only) | name search, `cragsNear` proximity search | ask KAYA (support@kayaclimb.com) |
| cross-refs | `mp_id` | `mp_id` on climbs and areas (kept with each record; `openbeta.find_by_mp_id()` can match an MP climb given its area's name, but nothing calls it yet) | — |

Terms: the Adventure Projects (Mountain Project) terms disallow automated/bulk scraping,
so that adapter is deliberately low-volume — one page per import, disk cache, robots.txt
honoured including its `Crawl-delay` (60 s on MP, so each further MP page or photo takes a
minute; documented APIs like Commons and Flickr are exempt from robots rules, which address
crawlers). The server downloads ahead in the minutes no harvest is waiting for (`DOWNLOAD_AHEAD`, on unless 0): the
Mountain Project pages and photos of each running area's next 8 climbs, which their harvests would ask for anyway, so
the same requests at the same pace, but done by the time a harvest gets there. *Import*, under *Jobs*, *Climbs*, takes one climb's link; a whole area is an area's job
(*Jobs*, *Areas*), whose list of climbs comes from Mountain Project in one request. A climb
imported on its own counts as the area's that lists it, and an area's job that comes to it
uses its mesh, or carries on from its harvest, rather than doing them again. KAYA's terms
prohibit scraping and circumventing their app, so the Kaya adapter only records links
and imports files you already hold: a pasted Kaya link becomes a climb named from the link alone, with no grade,
position, photos or links to other sources. Kaya's photos are its users', not open to use here. OpenBeta's adapter was
checked against its live API on 2026-12-10 (the Big Columbia Boulder's 9 climbs, with grades, position, MP ids and
photos); its name search finds areas only, not climbs, and the site itself has imported nothing from it yet.

**climbing-history.org** is a fourth source, for hard climbs anywhere (Mountain Project is thin outside the US). *Import*
(*Jobs*, *Climbs*) takes a climb's link (`climbing-history.org/climb/826/burden-of-dreams`): its name, grade, crag,
first ascent, and position (its own where the site has one, else its crag's). Its videos are the YouTube links in its
ascents' references. Instagram posts are only listed, never fetched. A list of its hardest boulder problems
(`climbing-history.org/hardest?discipline=boulder&grade=8C%2B`) goes in the *Start a job* box under *Jobs*, *Areas*, like an
area: with *First N meshes*, its hardest N, and its card says how far that's got. Its terms allow browsing and ask only
that automated traffic not load its servers, so pages are cached and requests seconds apart. A climb that's also on
Mountain Project here is linked to it by name and position: the Mountain Project climb is given the page's videos, and
its boulder is meshed the usual way too. The admin page's *Footage to ask for* lists the climbers whose footage is only
on Instagram, with a message drafted for each, to send yourself. `design.md` has the rest.

**The tabs.** Everyone has *Meshes*, *Outdoor*, *Indoor*, *Upload* and *?*:

| Tab | What's in it |
|---|---|
| *Meshes* | Every mesh, searched, sorted and filtered. A mesh's climbs open their details (photos, videos, where it is) under its card. |
| *Outdoor* | *Areas*: the areas with meshes, under the part of the world each is in; *Lists*: climbs from all over that belong together (climbing-history.org's hardest). Picking either lists its meshes. A phone has *List* and *Map* buttons to go between the areas' list and their map. |
| *Indoor* | *Gyms*, each a link to its page; *Boards*: the training boards that are the same in every gym (the Tension Boards, the MoonBoard's setups, the Kilter Board's layouts), with their variants. Boards with hold models show them (an editor opens each one's hold library); while none has any, a visitor sees "coming soon" and an editor the list greyed, with the gym captures that look like a board to confirm (a gym's page says which board a capture is, where none was found). |
| *Upload* | Your own photos or videos (or a .zip of them; HEIC photos are turned into JPEGs): added to a climb found by searching, whose mesh is then made again with them, or made into a mesh of their own under a name; for editors, a finished mesh; and what you've added. A video is kept, and its beta found as a YouTube video's is: the beta shows as the account's own beta does (under its name by default), while the video plays only for its uploader until they tick "anyone may play it" on its project's card. Greyed without an account, with how to sign in. |
| *Jobs* | The owner's alone: *Climbs* (import one climb's link, and every climb, with or without a mesh), *Areas* (areas' jobs), *Boards* (a job finds footage of a board, picked from the list or typed in by name: YouTube searches made by volunteers and web photos, ranked by what their titles say; fetching and lining them up isn't built in yet) and *Projects* (everyone's, the owner's own uploads among them). |

**Photos added to a climb** (*Upload*, with a climb picked) are never meshed by themselves. From the owner, an editor or
an account whose uploads are approved as they come (the *uploader* role), they join the climb's own photos at once; from
anyone else, once the owner approves them, from the phone's notification or the admin page's *People*. The climb is then
meshed again, with its boulder or its area's group as its card's *mesh again* would, and the owner's phone is told twice:
when the photos are added, and when the mesh made from them is there (with how many of them it placed). A climb whose
photos were never gathered has them gathered first. The card on *Upload* says how far it's got. *Take out of its climb*, on
that card for the owner, undoes it in one go: the photos leave the climb's own, and its mesh goes back to the version
before them, with that version's beta, size and scenery (or, if it was meshed again since for other reasons, is made
again without them). The version made with them is kept as an older one, which whoever added them can still open from
their card (*View it with these*), and beta marked on it is brought to the restored mesh where the two line up, each
set as it was: one kept private shows only to its owner.

The *Meshes* tab's search takes words from a mesh's name, its climbs' names and grades, its boulder or its area, and
lists under the meshes the climbs that match and have no mesh yet. The share button beside the box copies a link to that
search (`https://boulderme.sh/#find=evilution`; the older `#climbs=` links open it too). What the filter is set to shows
over the list, each part with a cross to drop it: picking an area under *Outdoor* sets the filter to that area.

Under *Jobs*, *Climbs* lists climbs by when their newest mesh was made, newest first, or by *Grade*, hardest first; the arrow
beside it turns either round, and the browser remembers both. Meshes of no climb are listed among them, tagged *mesh only*:
by grade, where their names end in one, else last, as climbs without a V grade are. Its search finds every climb from a
source by its name (*climbing-history.org*, *climbing history*, *OpenBeta*, *Kaya*), as well as those it names; Mountain
Project's name doesn't, as nearly every climb is from it.

Videos' frames: a video of one shot gives the sharpest frame of each equal stretch of it. One cut together from several
shots, over 15 minutes, or linked at a moment (`?t=2900`) gives its frames to the distinct views it has, from that moment
where there is one. The admin page's *frames* tier counts the meshes that would come out different (*Look for cuts*
finds them, *Remake by shots* remakes them).

### CLI

    python cli.py fetch  https://www.mountainproject.com/route/105835104/midnight-lightning
    python cli.py fetch  https://www.mountainproject.com/area/109861444/big-columbia-boulder   # area + problem summaries
    python cli.py fetch  https://openbeta.io/climbs/<uuid>
    python cli.py fetch  https://climbing-history.org/climb/826/burden-of-dreams
    python cli.py search "Camp 4 Boulders"              # OpenBeta by name
    python cli.py search --near 37.7417 -119.6035 --radius 1500
    python cli.py mp-csv 105833471 --type boulder        # Mountain Project route-finder export
    python cli.py harvest <climb url> ./out              # photos + sources.json + diversity.json
    python cli.py diversity ./out/photos
    python cli.py relevance ./out/photos [--anchors DIR] [--move]   # which are of the boulder? (report only without --move)
    python cli.py jobs [--server URL]                   # what restarting the running server would interrupt
    python cli.py offtopic-split [--limit N]            # sort photos rejected before CLIP into bouldering or not
    python cli.py inputs-check [--budget S] [--json]    # which meshes the code now would make from other inputs (no meshing)

Records are `climbs.common.Climb` dataclasses (`to_dict()` → JSON): name, kind, grade(s),
fa, rating, lat/lng + `coord_source` (route | area | parent-area | manual), elevation,
area_path, boulder_name, description/location/protection, images[], videos[], cross_refs.

## Linking meshes to climbs

* Every climb gets a row in `climbs`; `mesh_links` is many-to-many. Meshes also carry their own
  lat/lng (inherited from the first linked climb, editable).
* Create a project with a climb selected, or harvest from a climb page, and the resulting
  mesh is auto-linked and geolocated.
* A climb's card lists its own meshes, then its boulder: the boulder's own mesh (below), and the
  other climbs on it, marked ▣ where they have meshes of their own. Climbs share a boulder when
  their area paths match, unless the last area's name says it holds several (`... Boulders`,
  `... Area`, `... Cluster`). Areas used to link a climb to the mesh made for another climb on its
  boulder rather than mesh it; those links show as "made for" that climb, as such a mesh may not
  show the other side of the rock.
* `GET /api/geojson` serves climbs + meshes for the map tab ([Leaflet](https://github.com/Leaflet/Leaflet), OSM/OpenTopoMap).
* The *Meshes* tab sorts by newest, faces, photos placed, distinct viewpoints, coverage around the
  rock, or the share of its photos placed, either way, and *Filter* narrows it to what they're of
  (*Climbs*: one climb's; *Boulders* and *Groups*: as their cards say, under "On the cards" below), to the areas ticked,
  and, for each of those numbers, between a least and a most. A mesh of one climb, that climb's only
  one, is called by the climb's name and grades. Distinct viewpoints count photos taken
  within 15° of the same direction from the rock once, so many frames of one video count about once;
  coverage is how much of a full circle round the rock its photos see from above (`meshmetrics.py`,
  from where its photos were placed, kept in each mesh's `metrics.json`). Each card names the areas
  it was made for, with its first climb's Mountain Project path on hovering. Its title opens the mesh,
  and a *Mountain Project ↗* pill opens its climb's page there (a boulder's or group's: the lowest area
  its climbs are on); a boulder's or group's climbs fold under *N climbs*. The choices are
  remembered in the browser.
* **Rating a mesh:** *Rate ▴*, at the 3D view's bottom right, opens a box (folded away to start with, and again by
  *Rate ▾* or by hiding the notes) that takes bad, OK or good and a comment, which grows as it's typed. They're kept in the browser and sent to the site whenever either changes; the site keeps one of each per
  browser, wherever it's sent from (`cli.py mesh-ratings` lists them, with the comments). The Meshes tab sorts by everyone's average
  or your own rating (unrated past the bad end), and under *Filter* can hide those rated bad (1.5 or under on average, bad 1, OK 2, good
  3) or those you rated bad, and each card shows your rating and the average.
* On an area's card (*Jobs*, *Areas*), the boulder a climb is harvested for names its Mountain Project page, and each of its climbs opens
  under *Jobs*, *Climbs*, with its photos.

## Harvest → rough photogrammetry

1. Open a climb → *Harvest photos* (once it has one, *Check for new photos* adds what's new, and *Harvest from scratch*
   makes a new harvest beside it). Queries are built from
   the boulder name, area and problem name; geo sources use the coordinates. Everything lands
   in `data/projects/<id>/photos/`, with provenance in `sources.json`. YouTube is searched, and its videos fetched
   (or volunteers asked for both), alongside the photos rather than after them, each with its own progress bar, as
   Mountain Project's minute between requests makes its photos slow.
2. Only photos found for the climb are kept, so that its mesh shows it. The page photos and video
   frames that other harvests of its boulder kept still count as known photos of the rock for the
   filter below.
3. De-duplication, then the relevance filter (`climbs/relevance.py`): title cards and blank
   frames go, then photos that don't look like bouldering at all (CLIP), and photos from
   area-wide sources (web search, Commons, Flickr) must match known photos of the boulder from
   its climbs' pages or videos, or photos already matched to them, or if there are none, the
   largest group of photos that match each other. This mostly saves time, as COLMAP ignores most
   junk anyway. Rejected photos stay in `rejected/`, with a reason in `relevance.json`, and the
   project card lists them by reason, those that look like bouldering first, to put any back.
   Untick *filter off-topic photos* to skip it. `python3 cli.py offtopic-split` sorts harvests
   filtered before the CLIP check the same way. Matching search photos against known ones is most
   of a harvest's time on a small server (about 150 ms a pair on one core, nearly all of them junk
   tried against every known photo), so what's worked out is kept in `data/cache/relevance.sqlite`,
   by the photos' contents: each pair's matches and CLIP's verdict. A climb harvested again, or a
   boulder pooling its climbs' photos, only works out what's new. Its earlier run's verdicts stand
   too (`relevance.json`, when made with the same settings, and not one that rejected every photo and so
   kept them all): photos it kept, and title cards and photos that aren't of bouldering, aren't checked
   again; one it found matching nothing is matched only against photos it wasn't then. So a boulder
   meshed again judges only what's new, rather than re-matching everything, which took hours for one
   whose first mesh was made on another machine. The admin page's *Areas* section
   chooses how pairs are matched: brute force (the original, and the default) or FLANN's approximate
   nearest neighbours, 1.6 times as fast but missing about a tenth of the matches (design.md); each
   keeps its own record.

   **On machines.** Where machines connect to mesh (below), a harvest's filtering goes to one too, when
   one whose worker script is version 12 or newer has been in touch (*Filter harvests' photos on a
   machine that connects here*, on by default): it's sent the photos, the other harvests' anchors and
   what the server's cache knows of them, and sends back its report and the pairs it matched, which the
   server keeps. Machines take it before meshing, as the harvest waits for it; if none does within 3
   minutes, or it fails, the server filters as before. The machine also checks the viewpoints of the
   photos it keeps, which the server uses if its OpenCV is the same version, and otherwise checks itself.
4. Diversity check (`climbs/diversity.py`): with OpenCV, ORB matching + fundamental-matrix
   RANSAC between every pair to build a view graph. Pairs explained by a 2-D similarity
   (crops, re-encodes, pan/zoom) are discounted because they carry no parallax. The largest
   connected component ≈ number of photos COLMAP could register → verdict
   **good** (≥12) / **marginal** (6–11, or 3–5 among at least 10 photos, as the estimate is often far
   too low there, and COLMAP gives up within minutes when it can't place 6) / **poor** (the rest).
   Poor sets are not reconstructed automatically; add your own photos to the project and press
   Reconstruct to force it. In an area, COLMAP placing too few, or those it places making a mesh of under
   1,000 faces, counts as skipped, not failed.
5. Reconstruction runs COLMAP in internet-collection mode (per-image intrinsics,
   affine-shape SIFT, domain-size pooling, guided matching), picks the largest sparse model
   and requires ≥6 registered images before densifying with OpenMVS. With torch, people are
   masked out at every stage, so they don't get painted onto the rock.

Expect *rough* results: web photos mix cameras, seasons, chalk and people; a famous
boulder with dozens of distinct angles (e.g. Camp 4 classics) is realistic, an obscure
problem with three topo shots is not. Beta videos that pan around the rock are a good
source, and web search adds the most: DuckDuckGo took Midnight Lightning from about 30
placed photos to about 65, and from about 190k faces to about 540k.

Videos come from the climb's page and from a YouTube search for its name, V grade and area,
through yt-dlp. A result is kept only if its title names the climb, and the title or description
also gives its area, boulder or grade, as names like "Relic" aren't unique. Up to 6 videos are used,
the page's first. Each video's uploader, description and licence are recorded, and the uploader's
channel description too, along with any climber's height, wingspan or ape index stated in them
(`GET /api/videos`, and on the climb's card), for scaling meshes later.

YouTube is asked for one thing at a time across the whole server, 8-15 s apart. When it answers with its
bot check ("Sign in to confirm you're not a bot"), the server leaves it alone for an hour, then 2, 4 and 8
hours while it still does. Meanwhile harvests skip videos, finding beta waits, and the admin page's *Status* says until
when; volunteers fetch them if there are any ("Volunteers fetching YouTube videos"), or else an area's *look for new
videos* gets them later. A refused search pauses searches the same way, apart from downloads, and harvests meanwhile go
without searching (design.md has when searching would move to volunteers).

People are found in every photo before reconstruction, and their masks are kept in
`data/projects/<id>/masks/` (`<photo>.png`, black where people are), with the share of each photo
that is people in `masks/people.json`. In a capture of holds for a gym's library, nothing near the holds tapped is
taken for a person (`masks/holds.json`). Only photos without an up-to-date mask are looked at again.

Downloaded images stay on your server for reconstruction only; most are copyrighted by
their photographers. `sources.json` lets you credit or remove any of them.

## Mesh a whole area

On the *Areas* tab, paste a Mountain Project area URL, such as
`https://www.mountainproject.com/area/105720495/joshua-tree-national-park` (or several, one a line, which are taken in
the order given, top first, after any running already; an area entered again moves to its place in the new list; the
order is kept in the database, and each card shows its place, #1 first), and pick an order:

- **Most popular**, Mountain Project's own ranking.
- **Highest rated**, by average stars.
- **Most photos and videos**, judged from the pages of the next few popular climbs.

*First N meshes of each* stops each area once it has made that many meshes, in its order, so that, say, 1 meshes the
most popular climb of each of several areas unattended. A boulder meshed from several of the area's climbs (below) counts
once, and all of the area's climbs on it are harvested for it, wherever they come in the order. A climb or boulder that
fails, or is skipped for too few viewpoints, brings in the next, unless *Count failures towards limit* is on. Empty means
no limit. Entering an area again, or changing N on its card, takes it up again with the new settings: raising N goes on
from where it got to, without meshing again what's done (as long as the order hasn't changed). It keeps the list
Mountain Project gave when it was first entered, unless *For areas listed already, check Mountain Project for climbs
added since* is on, which adds those after the rest.

Areas whose lists overlap, as a subarea entered before or after the area holding it, share what's been made: a climb
meshed by one, on its own or with its boulder, is done in the other with that mesh. Those skipped or failed are tried
again.

*More options*, when starting an area or on its card, both on by default:
- *Don't mesh a boulder again from the same photos*: a boulder whose current mesh was made from the photos its climbs'
  harvests hold now isn't meshed again when one of its climbs comes round again (as after a restart interrupted it); that
  climb is done with the boulder's mesh. New photos, or a new climb on it, still mesh it again, as does *Rebuild*.
- *Keep the mesh before when a rebuild places fewer of the same photos, or lacks what it had*: COLMAP can place
  fewer photos of the same set from one run to the next. When a rebuild had every photo the mesh before placed and
  places fewer, the mesh before stays the current one, and the new one is kept as an older version of it. So it does
  when the rebuild places under 90% of the photos the mesh before placed, of those it was given (a solve of everything
  keeps its largest model, whatever is in it), or lacks over 5% of the mesh before's shown surface (`backend/lostsurface.py`:
  the two lined up by the cameras both placed, each mesh's `lost-surface.json` saying what was found); where the surfaces
  can't be compared, when it has under half the faces. Pieces the cleanup rule hid that the mesh before showed are shown
  first. None of this holds back a mesh made under newer rules. Rebuilds
  outside areas (Reconstruct, Retry, uploads) always do this; a version kept aside is made current from its mesh's Versions.
- *When COLMAP places under 75% of the photos, try 0 more seeds, keeping the best*: within one meshing, COLMAP's placing
  of the photos can be tried again with another random seed (a minute or so for most, much more for big boulders) while
  the model it keeps places under that share of them, and the model placing most is used. 0 in either turns it off, as
  it is by default since Nov 11, 2026 (areas that had the old default, 1 more seed, were changed to it): over 5 runs it
  took 72 minutes for 3 more photos, and *Placing the rest* (below) recovers photos the mapper left out for far less.

Its boulder problems are then taken one at a time until you stop, or the list runs out. A climb that shares its boulder
with others on the list is only harvested; once all of the list's climbs on that boulder are, the boulder is meshed from
all their photos (below), and each climb is done with that mesh, seen from where its own photos were taken. While one
of those climbs or its boulder is worked on, its card lists the boulder's climbs: grey until each is harvested, then green
with the photos (page photos and video frames too) it gives, or red if none; once pooled, what each gives after the
boulder's filter, and what the boulder's own search found. ★ marks the climb that brought the boulder in, the first of
them in the area's order. With more areas running than workers, those being worked on are listed first, the one with
the newest mesh first, and the rest say *queued* until a worker is free for them, or *waiting* while they have no
climb to take (waiting for volunteers, or for the rest of a boulder's climbs), when workers go on to the next area. A climb alone
on its boulder, or on an area holding several (as "… Boulders"), is harvested and meshed on its own. A climb or boulder
without enough photos is skipped, and the run moves on. A climb isn't meshed until YouTube has been searched for its
videos, here or by a volunteer: without one to search, it waits, tried again each day, and *Fetch the videos and searches
harvests went without* on the admin page asks a volunteer added since. *Mesh climbs without searching YouTube for their
videos first*, when starting an area or on its card, meshes them anyway. The admin page's *Areas* setting meshes every climb on its own
instead, as areas did from Nov 9 to 10, 2026, as a mesh made for a problem on one side of a rock may not show one on
the other side.

*Mesh N boulders from all their climbs' photos* makes each boulder with more than one climb on the
list a mesh of its own (below), harvesting first its climbs the list hasn't reached. *Try N skipped
climbs again* meshes climbs skipped for too few viewpoints that the viewpoint check would now let
COLMAP try.

*Low priority* puts an area after everyone else's work: its climbs are taken, and its projects' jobs (here and on
the machines, waiting now or made later) run, only when nothing else is waiting. It stays so through restarts until
*Regular priority*, or until the area finishes: what's asked for in a finished area (a retry, a mesh made again) goes
in turn with everyone else's, and so does the area if it's run again.

*Stop now* pauses the climb in progress and *Stop after this climb* finishes it. Every finished mesh
stays, and *Resume* carries on from the last step the climb finished. *Pause* beside one climb in progress
stops that one alone, while the area goes on with its others. It stays paused, through restarts too, until
its own *Resume*, and then goes next. Each climb in progress shows its whole job's bar and each running
step's, with who's doing that step (the server, a machine, or volunteers) and about how long it has left:
at its own pace once that's clear, or else from how long the step took in recent runs. On the *Projects* tab,
a project made for an area says which, and what it is there (a climb's own harvest, or its boulder's or a group's
mesh). Its *Stop* pauses that climb in the area, and before stopping or deleting any project the page says what that
does to its job, its meshes and the areas' climbs it's for. A project can't be deleted while its job or an area's
climb in it is running; an area's climb whose harvest is deleted keeps its mesh if it has one, or is harvested again
from the start. A server restart loses no more
than that, and it carries on by itself afterwards, unless you'd stopped it. It also stops by itself after 5 climbs in a row fail before finishing a
harvest, which usually means a network problem, or with under 50 GB of disk left
(`CAMPAIGN_MIN_FREE_GB`).

Meshes areas and projects made before the rules for what an area meshes last changed (which climbs make one boulder,
which photos the filter keeps: `MESH_RULES` in server.py, raised with each such change) are *old*. With the editing
token, they're tagged old in yellow on the Meshes tab, in the 3D view's bottom-left corner, and in a boulder's list of
meshes, and a climb's card counts its old meshes apart from its green count of new ones. Visitors' lists of a boulder's
meshes leave them out. The admin page says how many are left, and of their climbs (with those linked only "via"
another climb's mesh) how many have a mesh made under the rules, how many wait to be tried, and, listed, those tried
under the rules that no new mesh is of.

A climb whose only meshes are old, or that's linked only via another climb's mesh, isn't done any more, nor counted
among an area's first N meshes made. As its area runs, it's queued again after the rest of the area's list, in its
order, once for each change of the rules: one harvested before is looked for in every source again, adding what's new,
and meshed again whatever that finds (on a boulder meshed whole, its boulder's mesh is made again once its climbs are);
one never harvested is harvested and meshed as if new. Areas stopped or done aren't started for it; one running only what
was queued again (as after *Retry*) takes them after that, and then stops. The area's card
counts those queued so. A new mesh becomes the current one in place of each old mesh whose climbs it's of too, which
stays as an older version of it; one made under the same rules never does. A boulder's new mesh also takes over an old
one whose climbs linked only "same boulder as" it doesn't place, if they're on that boulder, as its boulder's mesh is
shown for them anyway; the server checks for these as it starts.

**Out of date, by tier.** Each mesh records what made it (`pipeline.json` beside it, then `inputs.json`'s `pipeline`
and `texture`): `PIPELINE_VERSION` and `TEXTURE_VERSION` in backend/pipeline.py, the tools' versions, and which
features its placing kept and why. Meshes from before that are counted as version 1 of each. The admin page counts,
beside the old meshes, those made by an older pipeline, those made from the CPU's SIFT without GPU SIFT's being tried or
after it failed (not where the CPU's was judged better), those textured by older texturing whose reconstruction was
kept (one whose texture is in several images comes back with its faces in another order, and its cleanup is put in
that order), and those with photos they weren't made from. *Texture again* colours the third kind again, keeping their shape:
on the machines that connect here, two at a time, after meshing (on this server, one at a time, where it meshes too),
and those still waiting at a restart carry on after it. The others' buttons queue them to be made again from the
photos they have, at low priority (after old meshes, and the CPU-SIFT ones last), on an area's climb of each: a
climb's mesh by rebuilding it, a boulder's by meshing its boulder again, a pool's by meshing its climbs together again. Where a check quicker than remaking can tell which meshes a
change touches, those get a tier of their own; only where none can is `PIPELINE_VERSION` raised (a change to how
photos are placed or meshed) or `TEXTURE_VERSION` (to texturing alone).

**When a boulder's photos aren't enough together.** Areas mesh a boulder whole first. When its climbs' photos together
are judged too few viewpoints, or too few of them can be placed together, its climbs with no mesh are meshed in smaller
pools where their photos match, and each left whose own photos are enough on its own (once since it was last
harvested). A machine's failure isn't taken for that: it's retried as it is. The admin page counts the climbs on
boulders from before this that would be tried so, and *Smaller pools, then alone* queues them at low priority.

**Meshes whose models might join.** Since the mapper's models are joined where they can be (*Joining the models*,
below), a mesh made before that from photos the mapper split may come out whole if made again. The admin page counts
the current meshes with another model of 6 photos or more of which at least 2 share 15 verified matches with photos the
mesh places (from `models.json`, without remaking anything), and that haven't had the join tried (`join.json`).
*Remake where models may join* queues them to be placed again from scratch at low priority. Where the join is refused
the mesh comes out as it was, and isn't counted again.

**Meshes OpenMVS cropped.** From Nov 15 to Nov 24, 2026, OpenMVS 2.4 guessed a region of interest for each mesh, chose
each depth map's neighbouring photos by it and dropped the dense points outside it (93% of Swing Dance Boulder's).
`backend/roicrop.py` reads from each such mesh's job log whether it was densified so and how much was cut (kept in its
`inputs.json` as `roi`; the server works it out as it starts). The admin page counts them, those cut over 20% and 10%,
and *Remake the cropped* makes them again from their cameras as they were, the most cut first. Editors see those cut
over 10% tagged "cropped N%".

**Made again from its cameras.** For a change to the dense steps alone, a mesh can be made again from its kept
reconstruction: its photos aren't placed again, only undistorted, densified, meshed and textured (about a quarter of
the tool time of meshing). What its cameras made comes over to the new mesh as it was: its reconstruction and features
(linked), where its photos were placed, its down, what it left out, which way it faces, its size and its beta. Each is
a job of its project at low priority, taken once no one's own job and no area's climb waits. A mesh that kept no
reconstruction is made from scratch instead. One that placed some photos collapsed (cameras and points shrunk to a
speck together, which the model check can't see) isn't made again this way, and the admin page counts it as needing
its photos placed again.

**Cameras placed collapsed.** COLMAP can place a block of photos (a video, say) shrunk with its points to a speck,
which leaves every angle and reprojection error as it was. The model check fails a model with 3 or more such cameras,
and after placing, any are dropped and their photos tried again against the rest of the model, keeping only those
that then agree with it. The admin page counts
the current meshes that have any (looked for once in each kept reconstruction), and *Place again the collapsed* remakes
them from scratch, with old meshes.

**The global mapper's unchecked placings.** COLMAP 4.2.1's global mapper was the default from Nov 15 to 17, 2026, before
its placings were checked, and some of its meshes have ghost sheets from cameras placed in the wrong spot
(experiments/mapper/global-mapper-issues.md). *Place again the global mapper's* on the admin page remakes those still
current from scratch, with old meshes. Such a mesh's photo count can include the misplaced cameras, so a remake placed
afresh replaces it unless it has under half its faces, however many photos it places; and *Restore lost surface* leaves
them out.

**A/B tests of COLMAP.** *Queue A/B tests of COLMAP* on the admin page meshes projects' photos with COLMAP 3.9.1 and
4.2.1, one after the other on one machine (which goes first alternates from test to test), as machines' work after
everyone's own and before meshes made again as theirs are old; nothing is meshed for the site. Empty, it queues the
usual set: Drifter/Smoking Boulder, 9f3b, Double Orifice, a 39-photo climb whose 4.2.1 model just failed its check, and
Caveman Boulder, whose global-mapper mesh had ghost sheets (experiments/mapper/global-mapper-issues.md).
Results (each run's tool time, photos placed, faces, its check, and whether it was placed twice) show beside the button;
each test's folder in `data/abtests/` keeps both meshes, their logs and `summary.json`. Machines do them from script
version 30 on.

**Adding photos to a model.** A mesh made again with photos it wasn't made from has them added to its model, its
cameras as they were, whatever asked for it (since Dec 9, 2026; before, only *Add new photos* on the admin page did,
and every other remake placed all the photos again): not an old mesh, one a tier would place again, one whose own
photos changed, or an area's *Rebuild all* (every photo placed again). A pool's photos keep those its mesh
placed when its climbs' harvests no longer have them. The dense cloud is carried over too (`backend/densecloud.py`):
each mesh keeps the cloud it was made from (`dense-cloud.bin`, about 12 bytes a point, offloaded with its features),
and the next is given its points wherever the new cloud has none near, less those its new photos see past
(`dense-carry.json` says how many), since OpenMVS's fusion of more photos drops surface fewer photos gave.
*Restore lost surface* on the admin page makes again, from their cameras, the twelve meshes found lacking surface an
older version had though they place its photos (`backend/lost_before.json`), with that version's photos densified
alone for the points to carry.

*Add new photos* on the admin page adds the photos a mesh wasn't made from to its model
(backend/incremental.py, through [pycolmap](https://github.com/colmap/colmap/tree/main/src/pycolmap) 4.2.1 in the machines' image), rather than placing every photo again: the new
photos' features made as the mesh's were, matched with every photo, registered with the model's cameras and lenses held
and refined alone, then levelled, sized and meshed as any mesh is. Only meshes that kept their features (since pipeline
version 2) can be; others are remade whole. It gives way to a full re-solve when the model would grow by more than half
since its last full solve, when under half of 6 or more new photos linked to it can be placed, when photos joined to it
by verified matches are left out that weren't at its last full solve, or when it passed its own check and fails it with
them. The full solve then stands only if it places 90% of the photos the mesh placed; else the add does (unless its
model failed its check), the solve set aside. Each new mesh keeps `add.json` saying which happened, and for a re-solve the gate and what it measured; the admin
page counts them, with the latest re-solves. In a job's timings, an add is the step *Add photos to its model*, and the
features-to-rest steps have no time; a re-solve has both. Machines take adds from script version 29 on.

An add that places none of its new photos, its model kept (no gate asked for a full solve, or the full solve didn't keep
the mesh's cameras), makes nothing, since the mesh it would make is the one it added to (since Dec 22, 2026; before,
the whole mesh was made again from the same cameras). That mesh stays its project's, and its `inputs.json` takes in the
photos tried, as a mesh made of them would have, so that they don't count as new photos until more come; then all are
tried again. `add-unplaced.json` beside it keeps its latest such tries, which the admin page counts. A capture taken to
add to another project's mesh that places none of its photos fails, saying so. Machines on an older image make the
mesh again, as before.

A mesh is *old by data* when a newer one, made under the same rules, is of every climb it's of, and was made from photos
it lacked (by what each was made from, `inputs.json`; where that wasn't kept, when its photos are some of the newer
one's). It stays current, and isn't deleted, but visitors' lists of a boulder's meshes leave it out too, and editors see
it tagged *old (data)*. The admin page counts these apart from the old ones, and lists in red, to decide, each pair that
fits neither (the same photos and a different result, say): *Old* calls it old by data, *Keep* leaves both as they are.

Each mesh keeps what it was made from in `inputs.json` (its photos and their hashes, what its boulder or pool was taken
to be and which harvests it pooled, the filter's version and settings, the mapper's settings, `MESH_RULES`), shown at
`/api/meshes/<id>/inputs`. Before raising `MESH_RULES`, `python3 cli.py inputs-check` (in Docker, `docker exec`), or the
admin API's `inputs-check` action, says which current meshes the code now would make from other inputs, and what
changed, from caches alone, with no meshing; and which it can't tell for, and why (design.md, "What each mesh was made
from").

*Retry N failed* tries an area's failed climbs again, each from the last step it finished. If the area
is running they go next, and if it isn't, only they run.

*Harvest again* gathers the photos and videos of every climb in the area that has photos of its own
again, from scratch, keeping their meshes, so it finds what's been posted since. *Rebuild N changed*
then meshes those whose photos changed, and *Rebuild all* meshes every climb with enough viewpoints
again, as after a change to the pipeline. On a boulder meshed whole, either meshes the boulder again from all its
climbs' photos instead (once, on its highest-ranked climb; *Rebuild all* even if they're the same photos), and pools of
climbs whose photos match, with any of those climbs in them, are meshed together again once their climbs are through.
These are queued like retries. A rebuilt mesh takes over
its climbs, and the one before it stays as an older version: *Show older versions*, under the *Meshes*
tab's *Filter*, lists those, and *Use this version* goes back to one. In the viewer, editors' *Versions* button
(over the bottom right's) lists every version of the mesh in view, with its faces, photos placed and when it was made,
and which have files in the backup, with *Bring back* to ask for them (kept 3 days from then before they may go again). The API can also look only for new videos
(`{"videos_only": true}`), and rebuild each climb as soon as it has new photos (`{"then_rebuild": true}`). *Retry* on a failed project does the same for
that one, and its card and log say what ended it, including when something outside the app killed a tool.

Jobs you start by hand go first, between climbs. Expect each climb to take most of an hour on CPU,
and about 170 MB of disk plus up to a few hundred MB of download cache. Mountain Project's export
stops at 1000 climbs: in a bigger area, these are its most popular 1000.

## A boulder's own mesh

**What's a boulder.** A climb's lowest Mountain Project area is often its boulder ("Drifter/Smoking Boulder"), but
sometimes a whole sector of them (Fontainebleau's "Bas Cuvier"). As an area reaches a climb, its lowest area's page is
read once (`area_kind()` in `backend/climbs/mountainproject.py`, kept in the `boulders` table): its name, then its
description, by how it speaks of itself ("this boulder", "main zone") and of how many rocks there are. Only one that says
it's one rock has its climbs pooled into one mesh; a group, or one that doesn't say, has each climb meshed on its own, and
those harvested for it as one before its page was read are meshed on their own too, whatever the area's limit.

**Pools.** In a group, or one that doesn't say, each climb's own photos are compared with its neighbours' as it's
done (a few of each, matched as the off-topic filter's same-rock check matches; with many neighbours, each with the 8
whose photos CLIP finds most alike), and once the area's climbs there are through, those of one rock are meshed together
(`settle_clusters()`), as a mesh of their own linked to each of them; not again from the same climbs. Every model COLMAP
makes is recorded beside the mesh (`models.json`), and climbs whose photos land in one together are linked by that as
well.

**What a boulder's mesh leaves out.**
- **Placing the rest.** Every reconstruction tries the photos COLMAP's mapper left out again, one at a time, against the
  model it finished (*Place the rest*, `_place_rest()` in `backend/pipeline.py`). Fewer of a photo's matches need to fit
  than the mapper asks for, and those that join are refined with the rest.
- **Joining the models.** Where the mapper made more than one model, each other one of 6 photos or more is joined to
  the largest if the photos allow (*joining the mapper's models*, `backend/joinmodels.py`), and one mesh is made of
  them. There are two ways models come apart, and a join for each:
  - *They share photos.* COLMAP's mapper may place a photo in a second model without joining the two. With 5 or more
    in both, COLMAP's own `model_merger` merges them by those photos and the whole is bundle-adjusted. It's kept if
    every photo of both is in it, each photo's points fit within 1.3 times what they did apart, and the model passes
    its own check.
  - *They share none, across a gap in distance.* A boulder photographed close up and from afar comes out as the
    close-ups in one model and its whole face in the other: COLMAP's matches reach across about a 3x gap in distance
    and no further. One model's photos are warped into the view of a photo of the other as one picture, which closes
    the gap; that picture is matched with the photo by [ALIKED](https://github.com/Shiaoming/ALIKED) keypoints and
    [LightGlue](https://github.com/cvg/LightGlue), which ties the photo to the other model; and the two are fitted
    together by those ties and by one's points lying on the other's surface. They're joined, the smaller moved rigidly,
    only if at least 2 photos are tied (3 where the two share too little surface to check by), the tied photos agree
    on how the models are turned, the ties land within 0.5% of a photo's size, the surfaces lie within 0.5% of the
    scene's size of each other, and leaving any one photo out moves the rock by under 1% of it. This one needs torch
    on the machine and fetches 50 MB of weights the first time.

  A join that's refused, or can't run where the mesh is made, leaves the models apart, as below. What happened is kept
  beside the mesh (`join.json`) and said in its log. `JOIN_MODELS=0` turns the step off.
  [design.md](design.md#models-the-mapper-makes-apart-joined-backendjoinmodelspy-dec-9-2026) has the measurements.
- **Scenes from the same run.** COLMAP's mapper makes a model of each set of photos that fit together, keeping any of
  6 or more (what a mesh needs). Every reconstruction records each model beside the mesh (`models.json`), and for each
  photo the mesh left out, the placed photo it shares most verified matches with (`write_models()`).
- **Which scenes count.** After a boulder's mesh, each other model is recorded in `rest.json` with why it counts or
  not (`rest_models()`). It counts if 6 or more of its photos were left out by the mesh, and it's tied to the boulder:
  - it holds a climb's Mountain Project page photo, or
  - 2 of its photos share 16 or more verified matches with photos the mesh placed (the bars the off-topic filter and
    linking climbs use).
  Frames of a video's walk in, or of another boulder it filmed, are tied to neither, so they don't count.
- **Meshing them.** Each scene that counts can be meshed once, apart, from the boulder's own filtered photos
  (`keep_rest()`, `run_rest()`), as another side or another rock. That mesh is linked to, and named for, the climbs whose
  own photos it places, whatever the area's limit. This is on by default (the admin page's *After each boulder's mesh,
  mesh apart each scene of what it left out that's tied to it*); off, a boulder's mesh only records them, in its log and
  `rest.json`. On Drifter's left-out photos the mapper made 4 models (a night scene, an overhang and a large pale
  boulder twice), and none was tied.
- **Deleting one.** A scene's mesh deleted while its boulder's mesh is current is meshed again from the same photos,
  which are kept with the boulder's project (and brought back from the backup if offloaded): nothing is fetched again,
  and the boulder's card stays a group meanwhile.
- **Instead of re-meshing.** This replaces meshing each climb the boulder's mesh hardly showed on its own from its whole
  harvest, which mostly made copies of the same rock from the same web photos.
- **By hand.** *Mesh the scenes boulders' meshes left out, tied to them* on the admin page queues every scene never
  tried, or cut short (a restart, no machine free, an error).
- **Older meshes.** Boulders' meshes made before the ties were recorded have what they left out worked out as the
  server starts, by the climbs with 6 or more photos left out, and stay groups while any has. Nothing meshes those
  left-out photos as they are, since nothing checks they're of a rock the boulder's photos see (for Drifter that made a
  mesh of a night scene elsewhere). Meshing the boulder again records its scenes and ties: *Mesh again the boulders
  meshed before ties were recorded* on the admin page does that for all of them (reading first what each one's Mountain
  Project area is, where it never was, and leaving out one whose page doesn't say it's one rock, as its climbs are pooled
  by their photos instead), or *Mesh the boulder again* on a climb's card for one. Either uses the photos as
  harvested; only problems on the boulder's page never harvested are harvested. An area's *Rebuild all* meshes its
  boulders meshed whole again too, but only those with two or more of its climbs on them.

**On the cards.** Meshes are named for what they're of, not how they were made. A mesh of several climbs' photos says how
many of them it places, each counted only on the mesh of its boulder that places most of its own photos.
- **Boulder** ("boulder · 7/9 climbs") needs all five of these:
  - Mountain Project says its area is one rock.
  - It places more than one climb, by their own photos.
  - It places some of every climb's own photos, for each climb that has any: at least one, and at least the admin page's
    % of them (0 by default, so one is enough). The admin page lists each boulder's mesh either side of that %, with
    the climbs short of it, and a boulder's mesh's log says how many of each climb's own photos it placed.
  - Every climb on it was harvested and had photos tried in its mesh. That includes every problem its page lists, which
    are made known and harvested before it's meshed. A climb whose harvest found no photos keeps it a group.
  - No scene it left out that counts (above) is waiting to be meshed, or made a mesh. One whose meshing was tried and
    made nothing, for too few photos placed, doesn't count against it. With meshing them off, a boulder's mesh with
    a scene that counts stays a group. Meshes from before the ties were recorded need instead that none of their
    climbs left 6 photos out, or that meshing those made nothing.
- **A climb's own photos** are its page's photos and its videos' frames. In a mesh whose reconstruction recorded the
  ties, a frame counts only where the mesh placed it, or where it's tied to a placed photo (16 verified matches), as a
  video may show the walk in or other boulders; page photos always count. The admin page marks the meshes counted so.
- **Group** ("group · 7/9 climbs"): any other placing more than one climb. That includes a boulder's mesh when what it
  left out made another mesh, and that other mesh, if it places more than one climb.
- **Neither:** a mesh placing only one climb is that climb's.

The Meshes tab's filter picks climbs, groups or boulders the same way. A climb's card says what its lowest area is,
linked to its page. The meshes made before boulders had their own (from one climb's project pooling its neighbours')
became pools as the server started, saying which climbs they show.

*Mesh the whole boulder* (*Mesh the boulder again* once it has one), on a climb's card (not for a group), makes a mesh of the whole rock from
every photo its climbs' harvests kept, in a project and mesh of its own (`<boulder> (boulder)`), which
leaves each climb's own mesh and harvest as they are. Climbs on it that have never been harvested are
harvested first, each in a project of its own, as an area would, which an area then meshes from when it
gets there. The pool takes each harvest's page photos and video frames first, the harvests taking turns,
then their other photos, up to 400; `climbs.json` in the project records which harvests were pooled for
each climb, and which of their photos are the climb's own.

Each climb is then placed on the mesh by its own photos, the ones from its page and its videos (a web
search finds the boulder, not the problem): it's seen from the middle one of those the mesh placed,
looking at where they all look (`backend/viewpoints.py`, `views.json` in the mesh). The climb's *Mesh*
button and the boulder chip on its card open the boulder's mesh from there, and the viewer's *Seen
from* menu moves between the climbs on it. Meshing the boulder again pools again and makes a new
version; the old one stays, as for rebuilt meshes.

A test copy's boulders can be moved to another server with what made them:

    python3 cli.py export-boulders bundle.tar --data <copy's data> [--boulder "Dino's Egg"] [--since 2026-11-10]
    docker compose exec -T bouldermesh python3 cli.py import-bundle /data/bundle.tar   # the bundle in ./data

The import adds the boulders' projects and meshes, the harvests behind them, and their climbs, matched
by their Mountain Project id, and replaces nothing. A public server's database is replaced each time
`deploy/ship.sh` runs, so import into the server you ship from.

## Beta: hold detection

The *Beta* button over the view shows a mesh's holds, coloured as the Tension Board app does: green start holds,
blue hand holds, magenta foot-only holds and red finish holds (start and hand holds can be used as feet
too). *Find beta*, at the foot of the list it opens (the site's owner's), looks at each video with frames placed in the mesh. A pose model finds the people in each
frame, and each is followed from frame to frame. The climber is whoever's hands went somewhere over feet that
left the ground, not the largest person in the frame, which a spotter standing in front of the rock often is.
Their hands and feet are cast onto the mesh, and the points where one stayed still for at least a second are
holds. Which of those are the climb's start and finish holds, and which aren't the climb's at all, is told from
every video of the climb together (*Start and finish holds, and whose holds count*, below). Holds only feet
touched are foot holds. Each video has its own holds, which can be shown or hidden. A picture
of its frame with its tracks and holds drawn on it is in *Debug* (below). Where its climber went is drawn as its climb's line
(below), not as a line for each hand and foot. It looks through up to 30 minutes of each video (*Minutes of each
video beta looks through*, on the admin page): its first 150 s frame by frame, and the rest wherever someone is on
the rock. Where nobody is (talk, other boulders, a rest between tries) it dozes, looking at one frame every 2 s,
so a send late in a long video is found without going over all that comes before it. A video longer than that
is looked through to its end, where its send is, not from its start. Expect a few minutes per video on a CPU, and
up to 85 for half an hour of video with someone on the rock throughout. Meshes built before Nov 3 didn't keep their cameras' lenses, and those before Nov 1
where their photos were placed, so they need rebuilding first. Each new mesh with video frames placed in it
has its beta found straight after, while its videos are still kept (*Find beta in each new mesh* on the
admin page's *Areas*); on machines that connect here, meshing comes first, then beta and size.

**Videos looked at before Nov 29, 2026 are looked at again** (*Look again at videos whose beta was found
before Nov 29*, on the admin page, on unless turned off there). Then the largest person in view was followed,
through a video's first 5 minutes. They're queued behind every mesh that has no beta yet, those with most to gain
first: videos nobody was found climbing in, or that were cut short; then those with goes and no send; then the
rest. Each video keeps the beta it has until what's found now replaces it, and for good if its video can't be had
or looking at it again fails. Most of the videos are in the backup. They're asked back a few meshes at a time,
only while the disk they're kept on has room above its floor and the data stays under the share of its cap that
starts offloading, and go back to the backup once looked at: the videos nothing needs are offloaded past
`VIDEO_CACHE_GB` (10 on the public server), and, where they're on another disk than the data's own, while that
disk has under twice its floor free. So how long it takes is set by that room, which comes back once a night. With
the cache on the public server's system disk it was about 12 GB a night, of some 41 GB;
`deploy/cache-to-volume.sh` moves the cache back onto the Volume, where it's what the cap's offloading % leaves
(24 GB on Nov 29, more if *Room for data*'s % is raised). The admin page says how many videos are left.
*Find again*, on a mesh whose beta is found, does the same for that mesh alone, ahead of the rest, and for every
video of it however it was looked at: each keeps what it has until what's found now replaces it. (It used to set
aside what was found at once, and ask volunteers for the videos.)

To see where finding beta goes wrong, an editor has a *Debug* button on each video in the list over the view. It
plays the video with what was found drawn over it: the climber the pose model saw (dashed where it wasn't sure), each
hand's and foot's point of contact, and the holds, ringed thicker while held. A timeline below shows which frames had
a climber and matched a placed photo, the video's goes at the climb (a send, a go whose holds show, and in grey a go
left out for the send; below), and each limb's holds, faint where they're set aside. The view follows along with dots where each limb met the
rock and bigger rings on the holds held; clicking one of the video's holds there goes to when it was first held.
`,` and `.` step a frame looked at. A video moved to the backup can be asked back from there.

*+*, beside the *Beta* button, lets you set the holds yourself: clicking the rock adds a start hold, and clicking a hold
again makes it a hand hold, then a finish hold, then a foot hold, then removes it, as setting a climb in
the Tension Board app does. These are saved with the mesh as a set of beta, apart from those found in videos.

Each account has one set a climb. *+* adds to the set chosen in the list if it's yours. Otherwise it adds to your set for
the climb, or starts one with the first hold, asking which climb on a mesh of several. Clicking the chosen set again
unpicks it. An editor may also pick another's chosen set there.

In the list over the view, the chosen set has its buttons under it: *Holds* (each hold's role and size, and taking it
out), *Rename*, *Delete*, and who sees it: *Under my name*, *Anonymously* or *Only to me*. Another's set has only
*Duplicate*, and *Copy* on a video's row makes a set of its holds.

New sets show as the account's setting says (*New beta I add shows*, in the account's dialog), under its name at first.
The first set it makes brings a tip saying so, with a way to that setting. Changing the setting lists the account's
sets that show otherwise, with a button to change them all to match.

The admin page's *Status* counts climbs under *Finding beta*: those checked (a current mesh of theirs, not an old one,
has had its videos looked through, whatever was found), those not yet (no mesh, only old ones, or not looked through),
and those whose meshes have no video frames to look in.

*Find beta in all N meshes not done*, there, queues every mesh with video frames whose beta hasn't been found, and *Stop
finding beta* unqueues them. Each being found has a bar: how far through its videos and the
frames of the one it's on, whether it runs here or on a machine that connects here. Beta is found one mesh at a time here, and on machines that
connect here as many at once as there are machines taking it (with or without a GPU: the pose model runs on the CPU,
about 1.4 s a frame on 4 cores, so 5 to 10 minutes a video), up to *Meshes to find beta in at once* on the admin page
(3), each with its own bar. Each runs on a thread of its own at the lowest CPU
priority, so it never holds up meshing, and a restart only pauses it. 148 meshes had 364 videos to look
at (Nov 2026): about 10 hours on the CPU, more while meshing runs alongside.

### Climbs' lines

A mesh shows a line for each of its climbs that has beta, drawn on the rock in cyan with the
climb's name beside it, as a guidebook's topo has them. *Lines*, by the *Beta* button, hides and shows
them, with the beta open or not. Clicking a name picks that line out, the others
going faint, and *Open climb* then goes to that climb; clicking it again undoes it. A line is 6 cm wide where the
mesh's size is known, else 1.6% of its height, so a long, low mesh doesn't make them thick.

A line is where the hands of the climbers in the climb's videos went on their goes at it (below): the
middle of the two holds their hands were on, from the holds a go began on to the last it held, and only
where that got further along the climb, so that holds felt or gone back to don't take it back and forth.
A send's is the climb, start to finish, and what the line starts as; without one it's the go the other
videos keep near for longest, cut back towards where they agree. Then:

- each point moves to the middle of the videos near it, and the line is smoothed along its length;
- it's kept to the rock: where a go's hands were next found on something else a way off, the part between
  is in the air, and is cut;
- it's carried on to the last holds its videos' hands reach past its end.

A climb nobody had a go at in any of its videos has no line, whoever was followed walking past it. One
whose videos' goes can't be told (no saying which way it goes) has a line along where hands were on the
rock, in whatever order. A climb whose only videos are also of other climbs on the mesh gets none, as
there's no telling which climb is which in them. Until Nov 29, 2026 a line was where the climber's middle
was cast onto the mesh, which is whatever is behind them: under a roof that's the ground below.

Lines are made once a mesh's beta is found, for every mesh with beta when the server starts (a second or
two each, at the lowest CPU priority), and again when its beta, its hidden pieces, its size, or which
videos are of which climb change. design.md has how, and what was measured.

**Start and finish holds, and whose holds count.** A video is rarely one clean ascent, and who is followed in
it isn't always the climber. So each video's holds are told by its *goes* at the climb, and the climb's
start and finish by every video's goes together (`backend/betagoes.py`; design.md has how, and what was
measured):

- A **go** is one stretch of climbing. It carries on over a cut to another camera, or the climber lost for
  a while, if they're found again no further back. It ends where they come back down or fall, and a hold
  only slapped before a fall wasn't held.
- The climb **starts** where the most of its videos' goes begin, and **finishes** at the furthest any go
  got. A go that began elsewhere began partway, and has no start holds. One that stopped short fell, was
  cut, or was lost, and has no finish holds.
- A video with a **send** (a go from the climb's start to its finish) shows that go's holds alone. Its row
  in the list over the view says *send*; *no send* means goes that fell short, whose holds all show; *no
  go* means nobody was found climbing (an editor's alone to see).
- Holds **set aside** aren't shown: touched by someone not on a go (a spotter, someone watching, the
  climber on the ground), on another try in a video with a send, or over a reach (1.75 m) from the climb's
  line. *Show N set aside*, for an editor, shows them faint.

Where a climb's videos say neither which way it goes along its line nor up (a traverse with no line), its
videos keep their holds, but none is a start or a finish. A video of two climbs on a mesh is told by their
lines alone, as before. *Copy to a set* copies a video's holds as shown. The holds given to the phone apps
for captures are still all those found.

**Hiding a line.** An editor has *Hide line* in each climb's row of the list over the view, and in ✎'s box. Visitors
then don't see that line, and editors see it faint. Holds are judged by it as before. It's kept in the mesh's
`lines_hidden.json`, a rebuilt mesh takes it and drawn lines over, and *Changes* (People) puts it back. *✎ line* in the row draws it again.

**Drawing a line by hand.** An editor has ✎ beside *Lines*: choose the climb, click the rock from its
start to its top, and *Save*. The line is laid on the rock through those points, in place of the one its
videos gave, or where they gave none (a mesh with no beta can have lines this way). It starts from the
line there is, so one that's nearly right needs only its last points undone and clicked again. *Remove
drawn* goes back to the videos' line. Holds are then judged by the drawn line.

A line from videos is one video's track, joined over breaks of up to 10 s where it carries on the same
way, moved to the middle of the others, and carried on at its top to the last holds two of its videos'
hands reach.

### Climbers' bodies

While a video plays beside the view, a see-through mannequin acts out the go on the rock, where one was made of it:
left arm and leg blue, right ones purple, climbing shoes on, and fingers on the holds the hands are on. The player's
*Body* button hides it, and this browser remembers. It shows from a second before the go to a second after.

*Muscles*, under the video, draws the body's limbs as bones with its muscles over them, each coloured by how hard it's
reckoned to work to hold the moment: grey-blue at rest, through violet, to magenta at all out. An arrow at each hand
and foot on a hold is the rock's force on it, and a line names the muscles working hardest. It's a rough estimate from
the pose and the holds: which muscles and which side work, not how near anyone is to their limit. Where the body isn't
in balance on the holds it has (one's missing, or it's moving), its muscles are grey and nothing's told.

A body also has a hand or foot on the rock where no hold was found for it, if the video shows it staying by the rock
and the body couldn't stay on without it (a hand on the top, a foot on a smear or the ground), or it's the other hand
beside one that's on (a hang on two hands). Those aren't holds of the climb, and aren't shown as any.

A climb's one go is made by itself, a send where it has one, else the go that got furthest: new meshes' first, and
before them, a mesh someone opens whose bodies are still to be made. The admin page's
*Bodies for every shown go* (Status, under Finding beta) asks for all the others too, after every other job on the
machines. A body is made again when its go's times or the mesh's size change, and let go when its climb's lines no
longer show the go. With the admin page's *Make again bodies made by older code* on, it's also made again when the
code that makes bodies changes: from what its frames showed when it was made (kept beside it since Dec 7, 2026), on a
machine's CPU without its video, or with its video and the GPU where that isn't kept or no longer fits.

They're made on machines with a GPU of 7 GB or more (worker script 40 on), with [SAM 3D Body](https://github.com/facebookresearch/sam-3d-body) (Meta's, under the SAM
License). A job that sees no CUDA GPU fails, saying so: SAM's code runs on nothing else as it is, and on a CPU a frame took
100 times a GPU's (`experiments/samspeed`). Its weights (2.8 GB) are kept on the server, in `data/cache/models/sam-3d-body/` with its `LICENSE` (not backed up), and handed out
only to approved machines, which keep them in their models cache. Without them there, none are made, and the admin page
says so. To put them there, from Hugging Face's `facebook/sam-3d-body-dinov3`, gated (ask for access, then `hf auth
login`): `model.ckpt`, `model_config.yaml`, `assets/mhr_model.pt` and `LICENSE`. Each mesh keeps `body.json` (which
goes, and any that failed), a `body-<key>.json` for each go with a `sam-<key>.json.gz` (what its frames showed: SAM's
bodies and the frames' cameras, about 300 KB), and `body.log`. How it's worked out is in
[design.md](design.md#climbers-bodies-backendbodypy).

### A climb's holds, to print or machine

A climb's holds can be had as files to make (`backend/holdsolid.py`, `holdkit.py`): each hold cut from the rock as an
STL in millimetres, lying on its flat back, with a hole for a 3/8" or M10 bolt into a T-nut and one or two for screws
that stop it turning.

- **Asking** (the site's owner alone, for now): a mesh's list of beta has *Make holds…*, where the mesh's size is
  known. Tick a set or a video, tap any hold to leave it out, then *Make…*. Holds the mesh shows too coarsely are
  ringed in orange and said, and made all the same.
- **3D printing**: the holds as the rock is, lips and all. The kit's README has the plastic, the settings (also as
  `print-settings.ini` for PrusaSlicer) and how strong to expect them. *Order prints at Craftcloud* puts the files in
  a basket there; each hold also opens in OrcaSlicer, Cura or Bambu Studio by a link.
- **Wood (CNC)**: smoother, like a wooden board's holds: nothing a cutter coming straight down can't reach, every edge
  rounded. *Smoothed over*, *Edges rounded to* and *Cutter* set how much. Download only: no machining service takes
  a file by a link.
- **Their backs** are cut for *the climb's walls*: one flat wall where the rock is flat enough, as few as it takes
  where it isn't. *For a wall … ° overhanging* cuts them for a wall of your own angle; *each hold's own rock* makes
  each as thin as can be.
- **What you get**: *Download all* (a .zip of the STLs, `README.txt`, `layout.svg` of where each goes on its wall, and
  `holds.json`), or each STL alone.

**No hold from here has been load tested.** The kit says how to test one near the ground before trusting it.

From a shell: `python3 backend/holdsolid.py <mesh folder> --video <tag> <out folder>` (or `--set <id>`; `--wood`,
`--smooth`, `--edge`, `--tool`, `--across`, `--wall`, `--plane own`, `--bolt M10`, `--head countersunk`, `--holds a,b`).
[design.md](design.md#holds-to-print-or-machine-backendholdsolidpy-holdkitpy) has how the solids are made, where the
settings are from, which services were looked at, and what isn't handled.

## How big a boulder is

Photogrammetry alone can't tell a boulder from a pebble. Once a mesh is reconstructed, it's sized from
the climbers in its photos: their limb lengths against usual body proportions, at the depth where their
hands and feet meet the rock. Where a video or its channel gives the climber's height or ape index, that's
used. People standing near the rock and Mountain Project's height for the problem count too, for less.
The notes over the view (ⓘ) then say about how tall the rock is near where the photos look, with a
range. Videos of one rock agree to about 10% on the median rock, and Mountain Project's height to about
25% for half of them ([design.md](design.md) has the rest). *Find size* finds it again. Meshes made
before Nov 8 haven't been sized: `curl -X POST localhost:8470/api/meshes/scale-all` queues them all (with
`-H "Authorization: Bearer $EDIT_TOKEN"` on a site with an editing token), at a
few minutes each, at low priority. A mesh is sized again when its beta has been found, and
`python3 cli.py span-check` (with `DATA_DIR`) compares the climbers' reach there with their limbs.

For your own photos, a bottle of known size gives a mesh its size better than any of these. Stand a 32 oz
Nalgene (or another bottle) upright at the foot of the rock, on ground that the photos also show, and get it
in several of them. On the project's card, pick it under *Something of known size in these photos* ("another
bottle…" asks its height). Finding the size then looks for bottles in the placed photos (Faster R-CNN, a 175 MB
download the first time), measures each one standing on the ground in the mesh, and goes by it most.

## Real photogrammetry

    docker compose up --build      # COLMAP + OpenMVS (+ OpenCV, ffmpeg, yt-dlp); first build ~10-40 min depending on cores

(`PORT=<n> docker compose up --build` if 8470 is taken), or natively on Ubuntu: `apt install colmap python3-opencv ffmpeg`, build OpenMVS (see
Dockerfile, including its one-line patch), `pip install yt-dlp`, then `python3 backend/server.py`.

**With an NVIDIA GPU** (and its [container toolkit](https://github.com/NVIDIA/nvidia-container-toolkit)), photo matching takes 2-3 minutes rather than
12 for 100 photos. Give the container the GPU with `docker-compose.gpu.yml`, which this makes the
default on that machine:

    echo COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml >> .env

It hands the GPU over as a CDI device, which needs the toolkit's spec: `nvidia-ctk cdi list` should show
`nvidia.com/gpu=all` (toolkit 1.18 and later make it at boot; otherwise
`sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`). Docker's `gpus: all` would lose the GPU
whenever the container's limits change (`docker update`) or systemd reloads.

It's used if COLMAP has CUDA, and has 4 GB of its memory free when matching starts. Otherwise, or if
it runs out partway, matching uses the CPU, so a shared GPU is fine. The top of the page says which
it would use now, and each job's log says which it did. `USE_GPU=0` keeps it on the CPU.

Finding people runs on the GPU too, where the image's torch has CUDA and 1.5 GB of its memory is free (8 times
faster than 4 CPU threads; `PEOPLE_GPU=0` keeps it off). Features for photos from the internet are found on the GPU
too, as plain SIFT (COLMAP has no GPU version of the affine shapes and domain-size pooling the CPU uses for them). If
the model made from them fails its own check (`backend/modelcheck.py`) or places under 70% of the photos that have
matches, the photos are placed again from the CPU's SIFT; `GPU_SIFT=0` uses the CPU's from the start. The dense step
makes one geometric-consistency pass over the depth maps, not OpenMVS's two (`GEOMETRIC_ITERS`).

Whenever a step falls back from the GPU to the CPU (a GPU run that failed, or GPU SIFT's placing that fell short), the
job's log says so in a line starting `FALLBACK:` (which a machine's worker script also logs as its own), and the server
keeps a line for it in `fallbacks.jsonl` in its data folder: the mesh, the step, why, where it ran, and for GPU SIFT
both placings and whether the CPU's did better (`"better"`). A round of [VGGT](https://github.com/facebookresearch/vggt)'s placing that fails is kept the same way
(step `vggt_round`: which round, its tolerances, the points it started from, and COLMAP's error); a later round's
failure leaves the round before's model for the model's check to judge, and what the failed round started from is kept
beside the mesh as `vggt-failed-round*.tar.gz`.

**Which COLMAP, and which mapper.** COLMAP 4.2.1 (`colmap4` in the image) does every step since pipeline version 2:
features (GPU SIFT, the CPU's SIFT as its fallback; photos GPU SIFT leaves out without failing, as a GPU out of memory
does, are tried again on it twice before the CPU's is used), matching, the mappers, the rest step, levelling and
undistorting. The image's COLMAP 3.9.1 is no longer used. COLMAP's incremental mapper places the cameras by default;
the global mapper (6-14 times faster on the benchmark's boulders, but it misplaced groups of cameras on a third of the
site's meshes) is the admin page's other choice, or `MAPPER=global`, with the incremental mapper whenever it can't be
used, fails, or places fewer than 6 photos. Each mesh has a `mapper.json` beside it saying which mapper placed its
cameras, and why, and since version 2 keeps its photos' features (`features.db.gz`, about 1.2 MB a photo: GPU SIFT
doesn't give the same ones again), for adding photos to its model later; meshes made 2 weeks ago have theirs
offloaded first when room is needed.
[design.md](design.md#the-global-mapper-backendpipelinepy-mapper) has the measurements, and what isn't known yet.
[benchmarking.md](benchmarking.md) keeps what's been measured about making a mesh faster without making it worse, what
was decided from it, and what to try next.

**Sharper textures.** COLMAP's undistorter blurs each photo a little as it resamples it, and the texture is cut
straight from those photos. So before texturing, the undistorted photos are made again from the originals with sharper
resampling (`backend/undistort.py`), each only where COLMAP's own shows the mapping is right. `SHARP_PHOTOS=0` turns it
off. [design.md](design.md#how-sharp-a-texture-is-backendundistortpy) has what was measured, and why OpenMVS's choice
of photo for each face was left alone.

**When COLMAP can't place the photos** (its mapper places fewer than 6), VGGT places them instead, and COLMAP refines
that. This needs the GPU with about 7 GB of its memory free. The first time, it downloads its 4.7 GB of weights into
`data/cache/models`. A mesh made that way has a `placement.json` beside it. `VGGT_FALLBACK=0` turns it off.
[design.md](design.md#when-colmap-cant-place-the-photos-backendvggt_placepy) has how it works and how well it did.

A reconstruction produces a textured `mesh.glb` (texture PNGs alongside), or an untextured
`mesh.ply` if texturing fails (which can still be sized, and have its beta found, but not cleaned up),
levelled assuming most photos were taken upright. On CPU,
OpenMVS's 11-photo sample set takes 3-4 minutes, and a 100-photo harvest about an hour.

A large mesh shows within seconds, as a simplified copy (about 150,000 faces, which the admin page changes, or turns off
with 0) with its texture at 2048 pixels; then its
texture as sharp as the device can use (4096 on phones and tablets, up to 8192 elsewhere) and all its faces come in the
background, and *Detail… N%* at the view's top right says how far that's got. A phone or tablet gets a mesh of 2 million
faces or more (the hardest climbs' mostly) as a copy of about a million in place of all of them, with all of them on
the *More detail* button at the view's top right (marked ⚠: it may be too much for the device); editing its stray pieces loads all of them first. ⚙ *Data use* chooses:
*Auto* (the default) fetches the rest at once unless the connection is slow (data saving on, or the preview came too
slowly for the rest to take under 30 s), when the view's top right offers *↑ detail · N MB* instead; *Everything* always
fetches it, and *Low* only on that button. The server makes these copies itself for every GLB mesh, new or old (`backend/glbpack.py`,
design.md, "Loading meshes quickly"), and a mesh's own files stay as they were, for downloads. The admin page shows how
many it has made, which it's making, and about how long the rest will take.

*Nearby* in the view's bar shows the meshes around the one in view: within 50 m to start (the box it opens changes the
radius), each placed by its coordinates, at its real size where that was found, upright, on the ground, with a red arrow
pointing north. Which way each faces is the best known of:
- **Turned by hand.**
- **The skyline in its photos**, matched against the horizon from elevation data, to about 10°. This works only where
  distant mountains show, as in the Buttermilks.
- **Its photos' compass readings.** Readings from three or more photos that agree come before the skyline.
- **Mountain Project's text** naming its face ("the north face", or an area named "... - Southeast Face"). This is a
  guess the others replace.
- **Unknown**, as when first made.

The skyline is looked at in the background once a mesh's size is known (*Work out which way each mesh faces from the
skyline* on the admin page, on by default, which also shows how far it's got). Most meshes stop in about a second, at
their place's horizon (`backend/skyline.py`, design.md, "Placing meshes together").

*Turn* (or clicking one in the view) turns a mesh; an editor's *Save facing* keeps it for everyone. Coordinates are
often 5-20 m off, and several climbs often share one point, so it's a rough layout (design.md, "Placing
meshes together"). *Ground* (on to start) lays the terrain under them, untextured, with a line every metre of height
(or 2 or 5 where steeper): USGS 3DEP's lidar elevation in the US (1 m apart where it has it, about 10 m elsewhere) and
IGN's in France (1 m), nothing elsewhere. Each mesh then stands on the ground at its point. Lidar often keeps big rocks
as ground, so the ground under each mesh shown is lowered to that beside it; a bump left near a mesh is often its rock,
where lidar has it rather than where the coordinates say. The squares fetched are kept in `data/cache/terrain`.
The red arrow points north from the edge of the mesh in view, and shows faintly through ground that rises over it. With
*Walls in the way: See-through*, double-clicking a mesh, even through the ground in front of it, makes the ground and
other meshes between it and you see-through around it, as the mesh's own walls are.

If a browser can't load a mesh's texture, the viewer tries it smaller, then says why on the view. Grey
on a mesh means no photo shows that side, including the backs of surfaces.

The settings, under ⚙ at the right of the view's bar, hold the mesh as *Surface*, *Depth* (its shape
alone, coloured from yellow for nearest to purple for furthest, or by *Height*, a line every tenth of the way),
*Coverage* (coloured by how well its photos saw each part: red where more are needed, by *Directions* seen from, by
*Detail*, the rock a pixel of the closest photo covered, or by *Measured*, how many photos agreed on the surface there
when the mesh was made, red where none did and it's a guess) or
*Wireframe*, what's behind it, how much detail to load, walls in the way, the person for scale, and colours. ⓘ beside it shows the notes over the view
(texture problems, stray-piece cleanup, how it was levelled and sized, and on a computer how to move round it), which are
hidden each time the page opens; a dot on it means a note came while they were. Its *Info* box and *Stray pieces* fold
away by their headings; *Stray pieces* starts folded, with its buttons still there. With them, a mesh whose size is clear has a person
of average height (1.75 m) beside it, for scale, or in front of the start of its beta and facing it, where it has some;
*Always*, in the settings, keeps them there with the notes hidden. The bar names what's in view, with the areas it was
made for in brackets.

*Solid* and *Scene* choose what's behind a mesh: the page's colour, or a sky over ground the colour of the
rock's foot, with a soft shadow under it (the default, until a browser chooses *Solid*). A mesh made from photos has a
backdrop painted from them in place of that plain ground and sky: the ground it stands on and what's round it, blurred
(`backend/bowl.py`, made on machines that connect here for each new mesh, and for older ones whose photos are still
here as the server starts; design.md, "A backdrop from the placed photos"). It's made from all of a mesh's photos, so
it's shown only where the site shows all its textures. Around a mesh with a splat (`scene.splat`, from
`backend/splat.py`), *Scene* also shows what its photos saw around the rock, behind the mesh and fading into the backdrop;
*Splats: Hide* leaves it out (they show by default). *Shown on this mesh, for everyone*, in the mesh's edit box (its
pencil), hides its splat or its panorama (sharp and blurred) from everyone: for editors on any mesh, and for an account on
one made from its own upload alone (not one its photos were joined with others' for). A splat too poor to show visitors
has no box there. The admin page's Changes can put it back. The admin page sets how far from the rock splats start
(`viewer.splat_clear_ground`, in times its radius on the ground: 0.6), which splats are too poor to show visitors
(`viewer.splat_min_psnr`: those drawing their held-back frames under 20 dB; the owner's viewer can still show them), and whether splats made without a
capture's scenery walk show (`viewer.splats_no_walk`, on), saying how many there are. Its *Splat fits* (under Compute) fits one capture's splat
again with smeared frames counting otherwise, or left out, and lists the latest fits' scores, each against the fit before it over the frames both were scored by
(a Splat only's fits share their frames' places, unless asked to place them again). A Splat only (the owner's capture of
the scenery alone, from the apps) is in nobody else's lists; its project's card (Jobs > Projects) follows its fit step by step
(its frames placed, read, then fitted), with the time each has left, as a mesh's steps are; *Share by link* on its card in the Meshes tab lets anyone given its link open it and walk through it,
on the site or embedded in another page, without its frames or where it was captured, until *Stop sharing by link*. What its walk glimpsed beyond its own room (through a doorway, in a mirror) is listed for its owner in the viewer, *Beyond the room*, each piece with *Look* and *Hide*: hidden is for everyone shown it.
*Erase*, beside them, is for what's wrong within the room (a smear, something hanging in the air): each click rubs out what's drawn within a ball round what's under the pointer, as wide as its slider says, for everyone shown it, with *Undo* and *Restore all*; the blobs stay in its file.
Fitting splats is off (`SPLATS=1` turns it on for new meshes, and `python3 cli.py splat <mesh_id>` fits one),
as it needs CUDA builds of torch and [gsplat](https://github.com/nerfstudio-project/gsplat), and the few photos most meshes are placed from make poor ones: design.md,
"Scenes around meshes". A splat is learnt from all of a mesh's photos, so it's shown only where the site shows all its textures.
A capture from the phone apps can walk round the rock for its scenery (the capture screen's *Scenery*): its frames
are fitted as a splat on a machine with a GPU once the capture's mesh is made, with a panorama of what's far off from
the turn the capture starts with, and shown whatever the texture setting, as they're the capture's own photos. People
are left out of the fit as they are out of the mesh: the capture's photos by their people masks, and the walk's frames
by the same masker, run on them as they're fitted (since Dec 10, 2026; those fitted before are fitted again).

The climbs list hides climbs without meshes until that box is unticked. Under *More options*, it can show only climbs
whose coordinates look wrong, or pick out those with more than one mesh (their own, pools of them with others, and their
boulder's), first in the list. *Hide old meshes* (made under older rules for what an area meshes, or covered by a
newer mesh of the same climbs from more photos) and *Hide meshes from a neighbouring climb* (the "via" ones) leave those
out of each climb's tags and counts, of hiding climbs without meshes, and of what *View* opens; both are remembered in
the browser. Each climb's *View* opens its mesh, and the one
in view is blue. *Random* opens any mesh; it's blue until one is in view.

On a phone, the page shows either the controls or the view. The controls' header holds *Viewer* (grey until a mesh is
opened, then with the climb in view named under it), *Random*, ⚙ (the same settings), *Volunteer*, and *Sign in* or
your account's name. The view's bar holds ← back to the controls, *Random*, *Nearby*, *Map* (which swaps the mesh for the map,
and then reads *3D*), and *Share* and ⚙ at its right end, back and those two staying in sight when the bar is too wide and scrolls; ⓘ is at the foot of the view, right of *Rate*. While a mesh loads, its progress shows over whichever is on screen,
and the view takes over once it's ready. Over the mesh it shows the climb's name, small, at the top, with the areas it
was made for under it, and ⓘ's notes when they're shown.

The map opens around the mesh in view, its narrower side 1 km across (the admin page's *The map opens around a boulder
this many km across*), with the point of its climb open as if clicked: the climb whose *View* opened it, or the one a
boulder's mesh is seen from, else its own climbs or its boulder's, if they're all at one point. Once the map has been
moved, it's left where it is.

**Links.** *Share* offers a climb's link, `/c/<its name>`, which opens its newest mesh; its boulder's, `/b/<its name>`,
which opens the boulder's mesh, or when it has several made apart (a side its main mesh left out, a climb's own), lists
them, each with the climbs it shows, to pick from; and the mesh's own, `/m/<id>`, which opens that one, with *Newest*
over *Rate* once there's a newer one: it's been rebuilt, or a newer mesh covers its climbs. A phone hands the link to its share sheet, to pick the app; a computer copies it.
The share button on each card of a mesh or a climb does the same with that climb's or mesh's link, without
opening it. The embed button beside it (`</>`) copies the HTML that shows that climb's newest mesh, or that exact mesh,
in 3D on another site's page: an `<iframe>` of `/embed/c/<name>` or `/embed/m/<id>` (`/embed/b/<name>` works too). It
shows the mesh's picture until *View in 3D* is pressed, and its title and *boulderme.sh* button open it here in a new
tab. Any site may embed them (design.md, "Embeds").
The names are given once and kept: the first climb called The Mandala gets `/c/the-mandala`, a later one its boulder's
name added, and a rename keeps the old name as an alias (design.md, "Links to climbs, boulders and meshes"). The
address follows the view, as the link that opens what's in it, and old `#mesh=<id>` links still open. *Meshes (n)*
over *Rate* lists the meshes of the boulder in view.

**Search engines.** `/sitemap.xml` lists the links of the climbs and boulders that open a mesh anyone may see, each with
the day its newest mesh was made, and `/robots.txt` points to it. Both need `SITE_URL`. Cloudflare puts its own rules
for crawlers ahead of that robots.txt. Register the sitemap with Google Search Console and Bing Webmaster Tools to see
which pages they've indexed.

**Two meshes compared.** For editors, `/m/<id>+<id>` opens two meshes laid over each other, as two meshes chosen from
this device are compared: coloured by how far apart they are, *Flip* (or holding Space) to show one then the other, and
*Line them up* to fit one onto the other. Either may be one of an A/B test's runs, `ab-<test>-<COLMAP version>` (the
admin page's A/B tests table links each test's two). Each is simplified by the server to about half a million faces
(COMPARE_FACES; made the first time, ~30 s for a 3M-face mesh, then kept in the cache) and fetched without its texture:
whole, Caveman's two took Chrome about a gigabyte and minutes to measure. The bar says how far each was simplified.

**Pictures.** Each mesh has a picture, on its card, in a boulder's list of meshes, and in its links' previews in chat
apps. The server draws them itself with the site's own viewer in a browser with no screen, from where its climb's
photos were taken, moved back to show the whole rock, as soon as the mesh is packed for viewing, and again when it's
rebuilt, levelled, cleaned up or textured differently. An editor can choose one: turn the view, then *Share* → *Use
this view*; *Back to automatic* undoes it. The Docker image for the server has the browser (about 0.6 GB); without it
(`THUMBS=0`, or no node and [playwright-core](https://github.com/microsoft/playwright) outside Docker) there are no pictures (design.md, "Pictures of meshes").
A link to the site itself previews with its icon (`frontend/preview.png`, drawn from the favicon by `app/make_icons.py`).

Each mesh's card has a bar of where its photos came from, by source, in the same colour for each
source everywhere. Hovering it, focusing it or tapping it shows each source's licence terms, and the
licence recorded for each photo where the source gives one (Commons, Flickr). It counts the photos
placed in the mesh, or for meshes from before Nov 1, every photo it was given.
`GET /api/meshes/{id}/sources` lists each photo with its URL, page, credit and licence.

A reconstruction is levelled from the phone gravity readings in its photos (those boulderme.sh's apps
record, or an iPhone's own), if any of its placed photos has one. Otherwise down is estimated by
assuming most photos were taken upright. The view shows both and how far apart they are, or why there's no reading. A mesh's size is found separately ("How big a boulder is").

Reconstructions come with stray pieces, so each one hides those that have under 1% of the main piece's
faces, or are over 5x sparser. This never changes the mesh's own files: on the view, *Edit* lets you
click any piece to hide or show it (resting the mouse on one tints it first), and *Remove cleanup* shows the whole
mesh again. While editing, *Cut* draws a line that cuts through everything under it, splitting any piece it crosses
from edge to edge into parts to hide or show; *Hide area* hides the faces you draw around (only the nearest surface,
unless *and what's behind* is ticked); *Show area* shows hidden ones again; *Undo* takes back the last 20 changes, any
of these, *Back to automatic* or *Remove cleanup*. Cuts and areas need every face loaded, not a simplified copy
(*Load all faces* fetches them). The download button leaves out whatever is hidden. It needs numpy, and only works
on GLB meshes.

Rock no photo saw can hide rock that was photographed: the inside of an arch is all most photos show, and from
outside only its grey back is seen. With ⚙ *Walls in the way: See-through* (the default), a mesh's grey backs show
the rock behind them through them, and they (and the person for scale) stay solid where there's nothing behind. Double-clicking a spot to look
at also makes anything that comes between it and you see-through around it, as you turn the view, until the view is
framed again. *Opaque* draws every surface solid.

## Phone apps

[app/](app/README.md) has Android and iPhone apps that guide photographing a boulder: they download a mesh and its
holds, show over the camera what still needs photos, take and judge each one, and record with it which way was down,
where the phone was and which way it faced. A capture uploaded from one is meshed together with the photos of the mesh
it adds to (`merge_capture()`), levelled and sized by the phone's readings (orientation.py, scale.py), and put on the
map where its photos' GPS fixes say once 6 of them agree to 5 m (`place_from_phone()`). Its mesh is kept beside the one
it adds to, linked to the same climbs and tied to it (`tie_capture()`, frames.py: one mesh's coordinates in the
other's, from the cameras they share, with that mesh's marked holds and views carried over); the Meshes tab says how
well, and has *Show this one first* to choose which of them their climbs open. Meshing a capture's project again fits
all the photos into a new mesh. What took each upload's photos is kept with its project. The apps have had little use on
phones so far (the first real captures were on Nov 30, 2026).

## Gyms

A gym capture from the apps (*Gym capture…*, a climb by its holds' colour; or *Add gym holds…*, the holds tapped
photographed from each side, with no turn on the spot: [app/README.md](app/README.md)) is put in the gym it
was taken in: the nearest within a quarter of a mile, else a new one there (the admin page's radius; the page's *Indoor > Gyms* lists
them and shows them on a map (`/gyms`), and an editor renames one on its page). Where it was taken is the middle one of its photos' own GPS fixes; an
editor can also move a capture to another gym, or to one of its own, from the gym's page (*Wrong gym?*). Once its mesh is made, its wall is split into flat panels and what
stands out from them is its holds (`backend/gymwall.py`, `holdlib.py`). Each hold is looked up in the gym's library
by its shape, at any turn, and added if it's new. So a hold seen only from below in a later set is known all round:
the viewer draws the library's model of it there (*Gym holds: From the library*, in the settings).
Not every bump on a wall is a hold: one with no sides (a seam between two sheets of wall), one that's a sliver of the
next wall, one that goes on further than is looked (a mat, the wall beyond), and one on a floor that wasn't tapped are
left out. A wall needn't be quite flat: a hold stands out from the wall as it is around it. In *Add gym holds…* a hold that wasn't tapped is
added only if it was seen all round, as those beside a tapped hold are mostly cut off by the capture's edge.

- **A gym's page** (`/gym/<id>`, picked from the gyms' list or their map, and shown in the page's right side): its captures, its walls (each panel's angle and size), and its library, each hold a
  small model to turn, with what a hand gets from it in words (`backend/grip.py`, measured as each mesh is looked over).
  Each is drawn square on, as on a vertical wall seen from in front, and one with a single edge or face to grab is
  turned to have that at the top.
  Each capture says who it's from: "anonymous" for an account that shows its uploads so (as accounts start; the
  box is in the account's panel, apart from the one for beta), though editors see the name.
- **The library is sorted by type, then colour**: jugs, crimps, edges, pinches, slopers, pockets, chips (footholds:
  small, with no clear edge), volumes, and those too little was seen of to say. The sorting is automatic, from each
  hold's shape (`backend/holdtypes.py`), and rough: an editor puts a hold right with its type box, and says of a
  volume whether setters treat it as part of the wall or move it.
- **Editors hide or delete holds**, one at a time or several ticked at once. A hidden hold is listed for editors
  under the rest; a deleted one is left out of the page, the apps, the viewer and the setter, and can be restored
  from *Deleted holds* at the bottom.
- **A hold's photos**: opening a hold lists the captures it's seen in, each with links to the photos that see it
  best, shown with a ring round the hold. A click outside the hold's view closes it, as Close and Esc do.
- **A hold's model is all its captures merged**: each adds what the others didn't see. Captures from accounts whose
  uploads are approved as they come are merged at once; others wait for an editor's *Merge* in the hold's dialog (a
  card says how many wait, to editors only). An editor can also *Leave out* any capture. Nobody is notified.
- **Captures taken only to add holds** (*Add gym holds…*) aren't in the *Meshes* tab's list: their holds are on the
  gym's page. Their meshes are kept (for the gym's walls).
- **Holds the library has only seen part of** are kept on the capture's mesh as a set of beta, *New to the gym's
  library*: the apps' *Capture hold closeups…* with that set photographs them from every side.
- **Walls** of captures that can be tied (shared photos, or one's photos placed against the other's mesh) are put
  together, so bare wall hidden under one set's holds is filled in by the next, and a capture's holds are cut with
  what the others know of its wall.

- **Who sees a gym** is the owner's to say on its page: *only me* (a wall at home: it, its captures and any other
  capture taken within its radius are the owner's alone), *editors* (as a gym starts), or *everyone*.
- **A new gym's first uploader is asked** in the app, on the upload's page, whether it's a public gym: if so it's
  everyone's and on the gyms' map, else its uploaders' and editors'. It's asked once for a gym: a later capture taken
  within the radius is of the same gym.
- **A gym nobody named is called what OpenStreetMap calls the climbing gym there** (`backend/gymnames.py`; the
  admin page's box turns it off), looked up in the background within 150 m of where its captures were taken, and
  said on its page to be from there. A name given by hand replaces it. A gym kept to the owner is never looked up,
  and the servers asked are told only a box of about 10 km that the gym is in.
- **Whose hold it is**: holds of one shape in different gyms are matched up (by their models, as a gym's library
  finds a hold again), so a hold's page says how many other gyms have it. An editor says which maker's hold it is,
  from the guesses in its dialog or typed, and that's said of the same hold in every gym. The guesses come from a
  catalogue of makers' holds fetched from their shops in the background (`backend/holdmakers.py`; the admin page's box
  turns it off): their pictures are compared with the hold's photos. The catalogue's pictures are for editors only.
  A shop that starts refusing it (or lists far fewer holds) is notified to the owner, and every shop's last fetch is
  listed under that box.
- **A made-up gym** to try the setter on, which only the owner sees: `python3 backend/demogym.py <data folder>`.

Uploads in no climbing area (no climb, boulder or area of theirs, nor of the mesh they add to) are kept to editors and
whoever added them, as those not approved yet are. They're left out of every list, map and link's preview. Their photos open only to
who may see them, or by links signed for 12 hours (the page's) or 14 days (the notification's of what was added), and
what of their meshes' folders or details lists photos or says where they were taken is closed; the meshes themselves,
with their textures and pictures, open to anyone who has their address.

Every photo is sent without its metadata (`backend/photostrip.py`: where and when it was taken, the phone's readings,
anything after the picture), with only its colour profile and which way up it is. What's kept isn't changed.

It's tested on made-up walls (`tests/test_gyms.py`), and the first real captures (Nov 30, 2026) changed how holds
are captured and how a close-up's wall is found: [design.md](design.md#gyms-walls-and-hold-libraries-backendgymspy-gymwallpy-holdlibpy)
has how it works, what was measured and what isn't handled.

### A climb from the rock, set in a gym

A boulder's climb can be set on a gym's walls from the gym's own holds (`backend/replica.py`): which library hold stands
in for each of the rock's, where on the wall, and turned how. What counts, most first: that each hold is to a hand what
the rock's is (how deep and how wide it is for fingers, and which way its surfaces face, as gravity has them:
`backend/grip.py`); that the holds are as far apart as the rock's; and that the wall is as steep.

- **Asking for one** (anyone signed in): the two-holds button on a mesh's card, under its embed button, where the mesh
  has beta. It asks which gym: your own (*My gyms*, in your account's panel), or any gym by name while you've listed
  none. On a mesh of several climbs it asks which climb first; a climb with no beta is greyed, as there's nothing of
  it to set. The gym's *Climbs set here* page (`/gym/<id>/replicas`) then opens with the mesh looked up: pick one of
  its sets of beta or one of its videos' holds (listed under the climb each is of), and how to set it. It's made in
  the background, in a minute or so. That page finds other climbs too: its box searches as the Meshes tab does, or
  takes a mesh's link. The button's boards list stays empty until a board's holds have models.
- **Only a crux.** The setter sets all of a set's holds, or *Choose only some…*: the 3D view opens the mesh with that
  set's holds, and a tap leaves one out or puts it back (*Leave all out* first, to tap in just a move or two).
- **Yours until shared.** A plan is seen by whoever asked for it (and editors) until they press *Share it* on its
  page; then anyone who can see the gym sees it.
- **On T-nuts.** The T-nuts in a gym's walls, and the holes in its holds, are found in its captures' photos (the
  wall's drawing on the gym's page shows them as dots). *Holds on T-nuts* (ticked when 20 or more are known) puts
  each hold with a bolt hole of its over a T-nut, and says how far that moved it; unticked, holds go anywhere.
- **Describing its holds** (editors): the form and each plan link to `/describe/<mesh>`, where a hold you know is put as an
  edge, jug, pocket, pinch or sloper with its measures, and matched as that in place of what the mesh shows. It's kept
  with the spot on the rock, for every set and video that uses it.
- **Two ways to set.** *Any hold, anywhere* takes any library hold at any turn, each no more often than the gym has it.
  *Only holds where they are now* lays the climb over what's on the wall (a spray wall, or a gym you can't reset) and
  says which holds to use.
- **The plan's page** draws each wall with the holds on it, and lists them: the rock's hold and the gym's side by side
  in words (*edge, 20 mm deep, 95 mm wide (5 fingers), 10° incut, pulled down*), each hold's turn, how far it is from
  the one before, how unlike the two holds are, and the next best holds if that one's in use.
- **What it says it can't tell.** How well the rock's size is known (every distance scales with it). How coarse the
  rock's mesh is at each hold: on a mesh from web photos (triangles of 1 to 2 cm) holds are matched as bulges and
  dishes, not by what fingers get, and a hold captured close up with the app is matched finely. Holds the mesh doesn't
  show at all. Which of the gym's holds its photos only partly showed: the rest of such a hold's model is a guess, so
  it says how much, and holds seen whole are used where they come as close. How much steeper or less steep the wall
  is than the rock.

From a shell, without the site: `python3 backend/replica.py <data folder> <gym id> <mesh id> --set <set id>` (or
`--video <tag>`; `--as-set` for only the holds on the wall; `--keep` to keep the plan for the page).

It has been run on made-up holds and walls, and on one real climb's mesh against made-up holds. The first real gym
capture (four holds, close up) has no wall big enough to set a climb on: a gym needs its walls captured too, a few
metres of them. [design.md](design.md#replicas-of-outdoor-climbs-on-a-gyms-walls-backendreplicapy-grippy) has how it
works, what was measured and what isn't handled.

## Drone flights

`/flights` (editors; linked from the Upload tab) plans a drone's flight over a rock face from one photo of it, for
photogrammetry of rock too high to photograph from the ground. An approved plan is flown by an Android app of its own,
[BoulderMesh Flyer](app/flyer/README.md), on a DJI Mini 2. **That app has never flown a drone yet**, nor DJI's simulator.

- **Start** from any photo, or from a mesh's link: then its own photo's camera, the wall's size and tilt, its climbs'
  lines and a set of beta's holds are filled in. On a photo of your own, the wall's outline and any coloured line
  already drawn on it (a guidebook's topo, say) are looked for; *Trace a drawn line* follows one you tap, white ones too.
- **Say how big it is**: how far away the wall was, or a known length on it. Everything scales with this, so nothing
  can be approved without it.
- **What to cover**: the whole face; climbs' lines, drawn on the photo, from 5, 9 or 15 directions; holds, closest; and
  the surroundings, for the splat of the scene. All drawing can be undone, redone and cleared.
- **How far up, down, left and right**: all the way, to a height or distance, or to a place in the photo and a margin
  past it. Where the rock goes on past the photo, *all the way* carries on to the highest the drone may fly (60 m unless
  changed, 120 at most) or up to 15 m to a side (60 at most), marked to be flown only while the drone's own picture
  still shows rock.
- **A boulder** can be flown all the way round, and over its top. The photo doesn't show its back: say how deep it is, and
  walk round it first.
- **Follow a climber** up a line, or anywhere on the face, from an angle and distance you set (4 m at the least).
- **Approve** the plan as shown. Any change makes it a draft again.

**How near the rock.** The plan keeps at least 3 m from it, counted from 1 m in front of the flat plane the wall is taken
as. Both can be changed, the first to 0.5 m at the least, with a warning under 2 m. It knows nothing of trees, ropes,
wires or ledges, and says so. A DJI Mini 2 has nothing that senses them.

**Detail.** A Mini 2's pixel covers 1 mm of rock from 2.8 m away. A model with 1 mm triangles needs about 1.1 m; at the
usual distances holds get about 1.4 mm a pixel. Each plan says what its holds get.

[design.md](design.md#drone-flights-backendflightplanpy) has how it's worked out, and what's untested.

## Areas from GPS

An upload that isn't of a climb in an area here (a capture of a new rock, say) is put in the area its photos' GPS is
in, when meshing is asked for: an area listed here that holds the place, or else Mountain Project's area of it (the
parent of the area holding its boulders), which needn't be listed here. Where several are close by, as where Mountain
Project has one area for a place's routes and another for its problems, the one listing more problems than routes is
chosen, and the uploader is asked on the project's card and in the apps which it's in. The admin page's *People* tab
lists those put in an area automatically, to look over; until then, that area's moderators can't approve them.

Areas are looked up in an index (`DATA_DIR/areas.sqlite`), filled ahead of time, as Mountain Project has no search by
position (in Docker, run these with `docker compose exec bouldermesh python3 cli.py …`):

```
python3 cli.py area-index openbeta                # OpenBeta's copy of Mountain Project's areas: ~40 min; almost all US
python3 cli.py area-index mp <area URL> --max 100  # Mountain Project's own, from that area down, a page a minute
python3 cli.py area-index compare                 # what Mountain Project says against OpenBeta's copy
python3 cli.py area-for 34.0124 -116.1627         # the area an upload taken there would be put in, and why
```

Outside the US only Mountain Project's own pages have areas, so read down from a region before uploads come from it
(a minute an area: a few hundred take some hours). Its pages share the site's minute between requests with
harvests, so a long run is better on another machine, with `--index` and the file copied over. *Look up uploads with
no area yet*, on the admin page, does those that came before the index.

## Run it as a service

To have systemd start the Docker Compose stack at boot, restart it if it fails, and keep its log:

    sudo deploy/install-systemd.sh              # writes /etc/systemd/system/bouldermesh.service
    docker compose down                         # if you'd started it by hand
    sudo systemctl enable --now bouldermesh
    journalctl -u bouldermesh -f                # its log

It runs as the user who ran the installer, who must be in the `docker` group, from this
directory, and reads `.env` here (`COMPOSE_FILE` for the GPU, `PORT`). Each start rebuilds the image
first, which takes seconds when nothing has changed, so `sudo systemctl reload bouldermesh` deploys
new code, replacing only the app's container (`restart` stops [Caddy](https://github.com/caddyserver/caddy) too, in the public setup, and so refuses visitors
meanwhile). Reinstall the unit when `deploy/bouldermesh.service` changes (`deploy.sh` does). To remove it: `sudo systemctl disable --now bouldermesh`, then delete the unit file.

**Restarting.** A restart only pauses areas' climbs and finding beta, which carry on afterwards. Jobs started outside an
area (a harvest or reconstruction started by hand, a retry, recolouring from the admin page)
can't carry on by themselves. So when it's stopped, the server takes no new work and first waits up to 10
minutes for those jobs, if they look like finishing by then. Its log and the top of the page say what it's
waiting for, and stopping it again stops it at once. Those it doesn't wait for are queued again as the server
starts, in the order they were asked for: one that had started carries on from the last step it finished (taking up
its mesh's job on a machine, if one kept it), one not started yet as it was (deploy.sh lists them as "queued again
after"). Only a project from before jobs were recorded comes back *interrupted*, for *Retry*. To see what a restart would interrupt now:

    python3 cli.py jobs                         # exits 1 if a restart would interrupt anything

**When it hangs.** A job whose progress hasn't moved for 20 minutes while the server stays busy (half a core or more of
its own threads' time) gets what each of the server's threads is doing written down, in
`data/diagnostics/threads-*.txt`: the threads busiest first, with their CPU time, state and context switches (one
switching millions of times while it holds a core is spinning), each Python thread's stack, and [py-spy](https://github.com/benfred/py-spy)'s dump with
native frames, as where a thread spins inside a library. The job's log says where, and your phone is told; at most one
such dump every 30 minutes. To write one down at any time, or to look interactively, on the server:

    docker kill -s USR1 bouldermesh-bouldermesh-1                      # a dump, as above; the log says where
    docker compose exec bouldermesh py-spy dump --native --pid 1       # or py-spy top --pid 1

The server lets any process of its user attach to it (`diagnostics.allow_tracing()`), as Ubuntu's Yama otherwise only
lets its parent; the container's other limits (no capabilities, no new privileges) stay as they are.

## Putting it on the public internet

As it comes, anyone who can reach the port can change anything, which suits a LAN and nothing else. The public
setup puts Caddy in front for HTTPS, keeps the app's own ports on the machine itself, runs the container as an
ordinary user, and makes the site view-only for everyone but you:

    mkdir data                                  # owned by the user the container runs as: uid 1000, a fresh machine's first user
    echo SITE_HOST=boulders.example.com >> .env  # its name in DNS, pointed at this machine, for the certificate
    echo WWW_HOST=www.boulders.example.com >> .env  # optional: a second name, also pointed here, that redirects to the first
    echo EDIT_TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(24))") >> .env
    docker compose -f docker-compose.yml -f docker-compose.public.yml up -d

Visitors see meshes, climbs, beta and areas (how far each has got, and what's done and next, without the controls that
start or change one); *Sign in*, with the token or an account, brings the rest.

The image isn't built there: compiling COLMAP wants cores and memory a small server hasn't got, so the public setup runs
one built elsewhere. On a machine with the meshes to show:

    deploy/build.sh                          # from the commit checked out: bouldermesh:public (2.5 GB), bouldermesh:gpu (10.4 GB),
                                             # and <registry>:<commit>-cpu (2.9 GB), for machines without a GPU
    deploy/ship.sh you@boulders.example.com bouldermesh:public   # pushes both, the server pulls its own; meshes, database

The server's image has torch's CPU build, as it meshes nothing itself. The GPU one, with the CUDA libraries VGGT needs, is
for the machines that mesh (see "Running reconstructions elsewhere"). The server pulls its image from the
registry, so a ship moves only the layers that changed, usually a few MB. Its earlier builds' images go once nothing runs
them. `NO_PUSH=1` sends the image whole instead. `GPU=0 deploy/build.sh` builds only the server's and the CPU workers'.
Those, from `deploy/worker-cpu.Dockerfile`, hold only what filtering photos and finding beta need (Python, OpenCV, CLIP on torch's CPU
build, ffmpeg, and [rtmlib](https://github.com/Tau-J/rtmlib)'s pose model on [onnxruntime](https://github.com/microsoft/onnxruntime), which downloads 150 MB the first time), for x86-64 and ARM64
(Apple Silicon Macs), under one name; `CPU=0` skips them. Where Docker here can't build ARM64 images (no QEMU registered
with the kernel, as on hal), build.sh builds x86-64 only, and ship.sh then has GitHub build the ARM64 half on its ARM64
runners (`.github/workflows/worker-cpu-arm64.yml`, about 15 min), which adds it to the same name. Its commit must be on
GitHub for that; `gh run list -w worker-cpu-arm64.yml` shows how it went.

Areas are stopped in the copy, so nothing runs there by itself. Projects' photos don't go, so their cards show none, and
the database there is replaced each time, all but the settings changed on its admin page. Once the public server harvests
by itself instead ([volunteers.md](volunteers.md), "The public server harvests"), `HARVESTS_HERE=1` in its `.env` makes
ship.sh send it only the image, as its database and meshes are then the only copies (`IMAGE_ONLY=1` does that for
any machine). `PHOTOS=1` sends projects' photos and masks as well (about 9 GB from hal's 1,667 projects on Nov 10, 2026),
which rebuilding, retexturing and finding size there need, never replacing any it has. Or push the image to
a registry (see "Running reconstructions elsewhere"), put `BM_IMAGE=ghcr.io/<github-user>/bouldermesh:latest` in `.env`,
and `docker compose -f docker-compose.yml -f docker-compose.public.yml pull`. Ports 80 and 443 must be open to the world.
To run it under systemd as above, put `COMPOSE_FILE=docker-compose.yml:docker-compose.public.yml` in `.env` too (with
`docker-compose.gpu.yml` between them on a machine with a GPU) and install the unit; its build step then has nothing to build.

**Deploying, once the public server harvests by itself** (`HARVESTS_HERE=1` in its `.env`), from hal's checkout, where
the images are built (hal's own copy of the site was stopped on Nov 10, 2026: a deploy is only the public server's):

    ./deploy.sh

which builds and ships the images (`deploy/build.sh && deploy/ship.sh bouldermesh bouldermesh:public`), asks the server
what a restart would cost (`cli.py deploy-check`), and then pulls and restarts it there (`git pull --ff-only && sudo
systemctl reload bouldermesh`, with Caddy taking up its Caddyfile first, and after making `debug/`, where the owner's phone's debug files go, on the system disk
rather than the Volume), and ends by saying which version the server then runs. Before building, it checks
that `ssh bouldermesh` works without asking for anything; if not, it adds the key `~/.ssh/config` gives for that host to
the ssh agent, asking for its passphrase then rather than after the build (and without a terminal, stops there). Run it
in tmux: a closed connection ends it. hal's worker needs no restart: `deploy/bouldermesh-worker.service` runs a downloaded
copy of the script, which updates itself from the server, and every job runs in the server's own image. Only if the
unit runs this repository's copy (which never updates itself) is it restarted, with sudo. When a restart would lose work in
progress, it lists it with about how long each has left (`!` for what it would lose: a machine's copies, pictures,
backdrop or scenery job, which starts over; a job asked for; beta or size found here; harvests, volunteers' uploads, and
jobs no machine has taken yet only pause, and meshing, filtering, beta, size, repacking, texturing again and bodies on a
machine carry on through the restart, to be taken up after, unless the new version changes `MESH_RULES` or what the job
was asked) and asks: restart **now**, or **after** what's in progress finishes, the server taking no new work meanwhile, or
cancel (the new image is pulled, and runs at the next restart). Meanwhile machines still take a running harvest's
filtering, only no new meshing, and the drain ends by itself if `deploy.sh` stops renewing it for 5 minutes (it does
every 30 s), as when it dies or loses its connection. While it waits, it says what for every 30 s
(`cli.py deploy-check --brief`), stamped with hal's time, and `n` restarts now, `c` or Ctrl-C cancels. `./deploy.sh
--now` and `--after` choose without asking; without a terminal it waits, for at most `WAIT_MINUTES` (90). The server
answers these only from itself (`GET /api/deploy`, `POST /api/deploy/drain`), through `docker compose exec`.
`./deploy.sh --restart` restarts the server as it runs now, deploying nothing (no build, no `git pull` there), the
same way: asking, waiting or not; `--restart --after` waits without asking.

- Visitors see a pause of a few seconds, not an error: Caddy stays up and holds requests (up to 60 s) until the new
  version answers, which it does before the rest of its start ([design.md](design.md), "Restarting without refusing
  visitors"). Changes, machines and volunteers wait for all of it; `/api/status` then says `"started": true`. A mesh
  being looked at goes on loading throughout: Caddy sends its files itself from `data/fallback` until the start has
  settled, and the start's background work waits while visitors' requests are answered.
- It builds what's committed, other sessions' commits too: `git log` first says what would go.
- Changes to the database apply themselves when the server starts, and the Caddyfile and Compose files come with the
  pull. A change that needs a new setting in the server's `.env` says so; it goes in before the restart.
- The restart cuts off work in progress, but for meshing on machines: a climb hal is meshing carries on there, and its
  climb takes up the mesh after (a project's own, on *Retry*), unless `MESH_RULES` or its inputs changed; areas'
  climbs pause and carry on, and jobs started by hand get 10 minutes. On the server,
  `docker compose exec -T bouldermesh python3 cli.py jobs` says what's running.
- `deploy/backup.sh` runs on the server from its checkout, so a `git pull` there brings changes to it, with no restart.
- Changes only to what runs on hal (the worker script, the systemd units) need no deploy: restart the
  worker (`sudo systemctl restart bouldermesh-worker`), or copy a changed unit into `/etc/systemd/system/` and
  `sudo systemctl daemon-reload`.
- Volunteers' and machines' scripts from version 3 update themselves from the server once it serves a newer one (a
  higher `VERSION` in `volunteer/bouldermesh_volunteer.py` or `worker/bouldermesh_worker.py`), between fetches or jobs.
  Bump `VERSION` when a change should reach them. Older copies stay as they are until downloaded again, and older
  volunteer scripts still fetch videos, not searches.
- `PHOTOS=1` isn't needed again. Never take `HARVESTS_HERE=1` out: the next ship would replace the server's database
  with hal's.
- Room for images: each build shares all but its last few layers (the code, under a MB) with the one before, and Docker
  keeps a layer once however many images have it, so a deploy that changes code takes almost no room. Only a change to
  the Dockerfile's earlier steps (the packages it installs, as for VGGT) brings new layers of GBs. build.sh keeps this
  build's names and the one before's (`KEEP_BUILDS`, 2) and drops older ones', deleting the images that leaves nameless,
  unless a container uses them; ship.sh deletes the server's unused images before sending one. `GPU=0` skips the
  machines' build when nothing about meshing changed. `docker image prune` is safe whenever: it deletes only images with
  no name that no container uses. `docker image prune -a` would also delete named ones no container runs, such as the
  build hal's worker runs between jobs, and `docker builder prune` the build cache, after which the next build compiles
  COLMAP and OpenMVS again.

**Changing things.** With `EDIT_TOKEN` set, the page has a *Sign in* button in its header: enter the token there (it
stays in that browser) and the controls appear, with the *Jobs* tab (the owner's: an editor's account has the controls without it). The button is then replaced by
*Forget edit token*, which forgets the token in that browser. On a phone, rather than type it, press *Show a QR for
a phone* on the admin page and scan it, with *Scan* in *Sign in* or with the phone's camera app. The QR holds a code that
gets the token once, within 5 minutes, not the token itself; each use is logged, and sent through [ntfy](https://github.com/binwiederhier/ntfy) if notifications
are on. The camera app's link needs `SITE_URL`, which the public setup sets from `SITE_HOST`. Without the token, the
site shows only what's there, and every change sent to it is refused before its body is read, and logged with the sender's address. Scripts
send `Authorization: Bearer <token>` with each POST, PATCH or DELETE: the editing token, or an account's whose role
allows the change (`backend/accounts.py`). Viewers need nothing. Leave `EDIT_TOKEN` out of
`.env`, or set `READ_ONLY=1`, for a site no one can change from a browser; the comments in `deploy/Caddyfile` show how
to refuse changes at the edge as well. Accounts, from invites or signing up, change what their role
allows, and the admin page's *Changes* lists who changed what (the editing token's as the owner's).

**The admin page** stays on this machine's loopback address (`ADMIN_BIND` is refused if it isn't private). Reach it through
an SSH tunnel, `ssh -L 36184:127.0.0.1:36184 you@boulders.example.com`, at `http://localhost:36184`, and set
`ADMIN_PASSWORD` in `.env` anyway. What the site may show is set there too, but the public setup already starts it as
*Source photos and video frames: free to copy, with links to the rest*, so the copies here of photos that aren't clearly
free to copy aren't served (most harvested photos are copyrighted: [content_rights.md](content_rights.md)),
and *Mesh textures: all*. `SITE_SOURCES` and `SITE_TEXTURES` in `.env` change those starting points; choices made on its
admin page last across `deploy/ship.sh`, which keeps the machine's own settings when it replaces the rest of its database.

**The Dev tab** of the admin page lists what coding agents put up to look at (comparisons, clips, reports), each with a
page of its own, until its Delete. They send it over SSH from any checkout, needing no deploy:
`python3 deploy/show.py "Title" --note "What to look for" --row "From the front" a.png="Before" b.png="After"`.
It goes in `debug/dev/` on the server (`bouldermesh` in `~/.ssh/config`, or `BM_SERVER`); only the admin page serves it. How fast each
send went, and how its SSH connection did, is kept where it's run: `python3 deploy/show.py --log`.

**A mesh made outside the queue** (an experiment's, on another machine) can be taken in as a project's mesh:
`python3 deploy/intake.py send <project id> <mesh folder> "Title" --note "how it was made"` copies the folder into
`debug/intake/` over SSH, and the server takes it in as it would a mesh it made: judged against the project's mesh
before, which it replaces or becomes an older version of. The folder is one as the pipeline leaves it, with at least
`mesh.glb` and `reconstruction.tar.gz`; every photo it places must be among the project's. `status` says how it went.

**YouTube for an experiment on another machine** goes through the server's volunteers too, as nothing else may fetch
it: `python3 deploy/ask.py new "Title" --video <id or address> --search "words"` writes an ask into `debug/asks/` over
SSH, the server asks its volunteers (after harvests' videos), and `python3 deploy/ask.py get <id> <folder>` copies what
has come from the server's video cache. `status` lists asks and `close <id>` ends one: until then, or for two weeks, its
videos aren't moved to the backup. The admin page's volunteers section says what's open. With `--soon`, an ask of
25 videos or fewer is brought before harvests' videos rather than after them. `--full <id>` asks for a video at its
full size (up to 2160p and 4 GB, where the usual is 1080p and 500 MB), 6 an ask at most: those are kept in the server's
`data/cache/videos-full`, for deleting by hand. One is fetched only if YouTube has it bigger than the cache's copy
(`status` says "no bigger" otherwise), and `--sizes <id>` asks only which sizes a video has: their heights and bytes.
`--full <id> --window 61-64` (repeatable) asks for only those seconds at full size, as clips kept 30 days unused
(volunteers.md, "Full-size clips").

**What else the public setup does.** The container has no capabilities, can't gain privileges, and runs as uid 1000
(`BM_USER` in `.env` changes it; `./data` must be writable by that user). Pages come with a Content-Security-Policy that
allows only the site's own scripts, by their hashes, and the two CDNs; images and map tiles from anywhere; and no framing.
If you change `frontend/index.html`, the hashes follow, but a new inline `onclick` or another CDN needs the policy changed
in `backend/server.py` (`CSP=0` in `.env` turns it off, and `CSP=<policy>` replaces it). Files under `data/` are served only
as meshes, textures, JSON or bytes, so nothing uploaded there can run as a page of the site, and uploaded meshes keep only
mesh, texture and material files. Meshes, photos and static files are sent with `Last-Modified`, and may be cached for an
hour (`FILE_CACHE_SECONDS`). The viewer asks for a mesh's files with its version (`?v=`, from `GET /api/meshes`), which
changes whenever anything sent for it would (how its texture is shown, its packed copies, its cleanup, its splat): at
such an address, files are kept a year (`MESH_CACHE_SECONDS`), as nothing there ever changes, though textures and splats,
which carry photos, only a day (`TEXTURE_CACHE_SECONDS`, also for textures without it), so that one the site stops
showing is gone from caches by then. A request with an old version gets what's there now, kept by no one. Cloudflare's
rule for `/meshes/` takes these times as they are, for its own copies and browsers'. Caddy compresses text, meshes and cleanups on the way (not photos, or what machines lent for
meshing fetch), and the app says each file's own size in `X-File-Size`, which [three.js](https://github.com/mrdoob/three.js) reads for its progress. The page itself is sent with `Cache-Control: no-transform`, so that a proxy in front leaves
it as it is: Cloudflare, for one, adds its Web Analytics script to free plans' pages unless that's turned off, and the
page's policy would only block it. Harvests fetch only `http(s)` URLs, and never from private, loopback or link-local addresses,
such as a cloud machine's metadata service (`HTTP_ALLOW_PRIVATE=1` lifts that, for tests).

**Room.** The public setup caps its data at 60 GB (`DATA_CAP_GB` starts it, and the admin page's *Room for data*
changes it; no cap elsewhere): measured every 10 minutes, and over it, volunteers are given nothing and areas take no new
climb (they say they're paused) until there's room again. *Room for data* also shows what takes it, and deletes the
photos the filter rejected, which are only kept to put one back by hand and were 92 of hal's 97 GB of projects. Fetched
videos have a cap of their own within it, `VIDEO_CACHE_GB`. With notifications on, your phone is told when less than
0.5% of the cap is left (about 5 climbs' and boulders' worth at 60 GB), and when the cap is reached, each once until
there's room again; *Room for data* changes the %, or sets a number of GB instead, and says how many climbs' worth both
are. Part of the data can sit on another disk: `deploy/to-system-disk.sh` moves `data/compute/jobs` and
`data/cache/models` (they come and go, or can be downloaded again, and the backup leaves them out) onto the public
server's system disk, mounted back at the same paths. *Room for data* then shows that disk in a section of its own, with
its own cap and warning (`storage.system_cap_gb`, `storage.system_warn_gb`), and the debug files kept there; the first
cap is then only for the Volume. With less than its floor (15 GB, `storage.system_floor_gb`, beside its cap; `OTHER_DISK_FLOOR_GB` starts it) free on that disk, volunteers and areas
wait, as at a cap. (`deploy/cache-to-system-disk.sh` did the same for all of `data/cache` from Nov 24 to Nov 29, 2026,
until `deploy/cache-to-volume.sh` moved it back.) Above 70% of the cap, what the backup holds and nothing uses is offloaded to it ("Offloading to the backup", below).
ship.sh deletes the server's images no container uses before sending a new one, so that each ship leaves only the build
before.

**What it doesn't do.** There's no general rate limiting: only each address's sign-in tries (10 an hour), reports,
comments and ratings are limited, answered 429 past that. `GET /api/meshes` is kept and made again in the background (saved
in `data/cache/mesh-lists/` for the next start), but a busy site still wants a cache in front: Cloudflare's free plan, with the name proxied and SSL mode *Full (strict)*, caches the
textures by itself and the meshes once a cache rule makes `/meshes/` eligible, limits requests, and hides the machine's
address, and Caddy still gets its certificate through it. Its proxy refuses any request over 100 MB, so the page sends
files in requests under 80 MB, and a bigger one in parts of 64 MB (`POST /api/uploads`), which carry on from where they
got to if the connection drops. Caddy's access log
(`docker compose logs caddy`) still names each visitor, as `client_ip`, because `deploy/Caddyfile` believes Cloudflare's
addresses when they say who it is, and so does the app's own log. A firewall can then let ports 80 and 443 in only from
those addresses ([cloudflare.com/ips](https://www.cloudflare.com/ips/)), so that no one goes around the proxy. Cloudflare
changes them rarely; the public setup checks its list once a day, and the admin page says when it no longer matches the
Caddyfile's, which the firewall should follow too. Each project's log is
public, as its project's card shows it, so it reveals where photos came from and the names of compute machines, not
credentials. Back up `data/` yourself: a mesh is an hour of compute. Compute credentials are kept as before
(encrypted on the admin page, or in `.env`), and cloud machines accept SSH only from this server's address.

**Backups.** Once the public server harvests by itself, its data exists nowhere else. `deploy/backup.sh` copies it each
night into `BACKUP_DIR`. It runs either on the server, into a Hetzner Storage Box mounted there (as now, since Nov 18,
2026), or on another machine (hal, before then), which pulls it over SSH with nothing connecting to that machine. Its
layout:

- `current/`: the server's `data/`, `debug/` (the owner's phone's debug files) and `.env` as they are now, its web
  cache and fetched videos included (`data/cache`, on the system disk, is copied through its mount), but not its models
  and terrain tiles, uploads in progress or work folders. The `.env` holds the editing token and the key saved credentials are encrypted with, so the
  folder is readable only by you.
- `db/<date>/`: that night's databases, kept a year (`KEEP_DB_DAYS`). The server copies them every hour into
  `data/snapshots/` with SQLite's backup API (`SNAPSHOT_MINUTES`), as copying a database in use isn't safe.
- `archive/`: kept for good, in the server's layout, what the server deleted or replaced that can't easily be had again:
  fetched videos, projects' photos, masks and rejected photos, meshes deleted, and the big files of meshes replaced
  (`deploy/backup-archive.py`). Each file once; one changed at the same path is kept beside it as `<name>.~<date>~`.
  Each run tells the server which fetched videos are here (`data/backup-archived.txt`), and sends back those it wants
  again. Fetched videos are only ever deleted from here, by hand, the oldest first: `deploy/backup-delete-videos.py
  <BACKUP_DIR> <GB>` lists them (`--yes` deletes them). Those the server offloaded are in `current/` until it forgets
  them: `docker compose -f docker-compose.public.yml exec bouldermesh python3 backend/forget_videos.py <GB>` (and
  `--yes`), and the next night's copy moves them here.
- `changed/<date>/`: the rest of what that night's copy replaced or deleted in `current/` (records rewritten, web cache
  pages), kept 30 days (`KEEP_DAYS`).

Each night's report says how much room is left on the backup's disk, and your phone is told when it's under
`WARN_FREE_GB` (200): `archive/` only grows, by several GB a day while areas run, so the backup then wants more room
(a bigger Storage Box, or `BACKUP_DIR` moved to a machine with more, with its keys and timers).

The server is in use while it copies, so a file can go between rsync listing it and copying it (replaced by a newer
version, moved to `rejected/`, deleted). That leaves this copy's file as it was, so nothing is lost, and the copy runs
once more straight away to take what those became. Kept files (meshes, photos, masks, videos) that went both times are
named in that night's report, and the admin page shows them in orange; the next night's copy brings them. A job's
staging folders (`data/compute/bm-*`) aren't copied. Any other error fails the night.

*Into a Storage Box, on the server.* A Storage Box can't run the script, and one far from the server (hal, in LA) is too
slow to write to over a mount, so the server mounts the box over sshfs and runs the script itself. The server then
holds the box's key, so the box's snapshots (*Snapshots* in the Hetzner Console, daily) are what protects the backup
should the server be broken into: they can't be deleted over SSH. On the box, turn on *SSH support* and *External
reachability*; then on the server (`uNNNNNN` the box's user):

    ssh-keygen -t ed25519 -N '' -C 'bouldermesh backup to storage box' -f ~/.ssh/storagebox
    ssh-copy-id -p 23 -s -i ~/.ssh/storagebox uNNNNNN@uNNNNNN.your-storagebox.de      # the box's password, once
    sudo apt install sshfs
    sudo cp deploy/bouldermesh-storagebox.service /etc/systemd/system/     # then edit its BOX there

then the commands at the top of `deploy/backup-storagebox.conf` (the services' drop-in, which runs them here, into the
mount, with the handshake run directly), and `sudo systemctl enable --now bouldermesh-storagebox.service`. Without the
mount, the script copies nothing (`BACKUP_MOUNT`).

*On another machine, pulling over SSH.* It uses a key of its own with no passphrase, which the server takes only for
reading its checkout with rsync. On hal:

    ssh-keygen -t ed25519 -N '' -C 'bouldermesh backup' -f ~/.ssh/bouldermesh_backup
    printf 'command="rrsync -ro /home/tom/bouldermesh",restrict %s\n' "$(cat ~/.ssh/bouldermesh_backup.pub)" | ssh bouldermesh 'cat >> ~/.ssh/authorized_keys'
    BACKUP_DIR=/data/tom/bouldermesh-backups deploy/backup.sh tom@178.105.53.11:     # once by hand, then each night:
    sudo cp deploy/bouldermesh-backup.service deploy/bouldermesh-backup.timer /etc/systemd/system/
    sudo systemctl daemon-reload && sudo systemctl enable --now bouldermesh-backup.timer

To back up now, outside the night's run, with what it's doing shown until it's done: `deploy/backup-now.sh`, on the machine running
it (it starts the service, follows its log, and says how it went; Ctrl-C stops only the following). Or from the admin page's **Back up now**: the server only notes the wish, which the backup's frequent run
(`bouldermesh-restore.timer`, every 5 minutes) reads through its handshake and answers with a whole copy at once;
nothing connects from the server to the backup. One copy runs at a time.

To restore onto a new server, put `current/data` in its checkout's `data/` and `current/.env` beside it, then copy a
night's `db/<date>/bouldermesh.sqlite.backup`, `volunteers.sqlite.backup` and `accounts.sqlite.backup` (from Dec 10,
2026) into `data/`, and `machines.sqlite.backup`
into `data/compute/`, each without its `.backup`, and `current/data/snapshots/relevance.sqlite.backup` (the filter's
cache) into `data/cache/` as `relevance.sqlite`. Delete any `-wal` and `-shm` files beside the ones replaced: the
databases are in SQLite's write-ahead-log mode, and an old log would be read as the new file's.

**Offloading to the backup.** Above 70% of the cap (*Room for data*'s *offload* %, `storage.offload_percent`; 0 never),
the server deletes, down to that %, what the backup holds and nothing uses any more, oldest first in each kind and in this
order: photos the filter rejected, after 3 days; fetched videos, once every climb they're of has been meshed (or skipped
or failed) and its beta has been found in each of its meshes (each video's as soon as it's here, not once all of a mesh's
are); the photos and people masks of climbs and boulders meshed 2
weeks ago, or skipped a month ago, none of whose boulder's climbs is still to be harvested or meshed; the features meshes
keep for adding photos to them, of meshes made 3 days ago; and the big files of older versions of meshes replaced 3 days
ago (but for 3 days after an editor asks a mesh's back, from its *Versions*). While the data's own disk has less than twice `CAMPAIGN_MIN_FREE` free (20 GB on the public server), it offloads
under the cap too, taking what's on that disk first: the fetched videos in `data/cache`, on the system disk, free nothing there. Areas stopped a day or more (*Room for data*'s *Offload the data of areas stopped a while*, on by default, and its
days) stop counting as in use: their climbs' photos and videos still to mesh may go too. Such an area, or a project, then
says *data offloaded* (in orange, saying how much); resuming it asks the backup for its data back first, or says it can't
if the server hasn't the room. Every stop of an area or a project is recorded (*Jobs stopped lately*, under the timings). The web cache's month-old searches and pages go too (the photos it downloaded, in `cache/http-kept/`, stay). Meshes,
the databases, and each climb's and mesh's records always stay. In two steps, so that nothing goes that the backup can't
be shown to hold: what's to go is marked (`data/offload.list`, which the backup reads first, and keeps whatever the server
does), and each of its files recorded with its size, time and SHA-1; it's deleted once a manifest from the backup shows it
holds each file as recorded. A job that needs photos that went (rebuilding, a boulder's mesh pooling a climb's, finding
beta or size) asks for them back and waits, as for a machine; the backup sends them back (into `data/restore-inbox/`,
which the server puts in place within 15 s). Each running area's next 6 climbs, those harvested for their boulder's mesh,
and the next old meshes being remade, have theirs asked for ahead of their turn, so that they rarely wait: only while
what's asked fits under the offload %, so that bringing it back never sends something else away. How long each wait was
is kept in `data/restore-waits.jsonl`, and the day's summary says what came back and what's waited 2 h or more. Areas' cards, the boulder panels and the old meshes' report say ahead of time how many
climbs need data from the backup. *Room for data* shows what's offloaded, marked, and asked back.

**Checking the backup.** After each night's copy, backup.sh sends the server a manifest of every file it holds of what's
offloaded or marked, with each one's size and time, and the SHA-1s of a few the server asks for (512 MB a night, those
checked longest ago first, `data/offload-sample.list`). A file offloaded that the backup lacks, or holds with another
size, time or SHA-1, is lost: your phone is told at once (urgently), and a job that needs it is blocked rather than left
waiting, at the top of the admin page in red, with *Re-mesh without it* (it goes on with what's here, which may replace a
current mesh with one made from less) and *Leave as is* (an area's climb goes back as it was). Nothing a blocked job
would make or replace goes ahead before that. Without a good manifest for 26 h (counted from the first start with this
check, before the first one), offloading pauses, and your phone is told once. The backup holds the only copy of what's
offloaded: a second copy, or a server big enough not to offload, is the real fix. Only one copy may hold the handshake
(a second, on another machine, runs without its key): two would each tell the server what they hold. On the server, the
handshake runs directly (`BACKUP_HANDSHAKE`, in the drop-in). Pulling from another machine needs a second key there,
which the server takes only for the handshake
(`deploy/backup-handshake.py`: saying when a good copy began, what's wanted back, and sending it):

    ssh-keygen -t ed25519 -N '' -C 'bouldermesh backup handshake' -f ~/.ssh/bouldermesh_handshake
    printf 'command="python3 /home/tom/bouldermesh/deploy/backup-handshake.py",restrict %s\n' "$(cat ~/.ssh/bouldermesh_handshake.pub)" | ssh bouldermesh 'cat >> ~/.ssh/authorized_keys'
    sudo cp deploy/bouldermesh-restore.service deploy/bouldermesh-restore.timer /etc/systemd/system/
    sudo systemctl daemon-reload && sudo systemctl enable --now bouldermesh-restore.timer     # what's wanted back, every 5 min

Where the backup runs on the server itself, `deploy/bouldermesh-restore.path` also starts a restore the moment something
is asked for (install as its header says).

Without that key nothing is offloaded, and the server can't know of any backup. backup.sh finds it as
`~/.ssh/bouldermesh_handshake` (`BACKUP_HANDSHAKE_KEY`). Through it each night's copy also says how it went
(`data/backup-report.json`): the admin page's *Backups* shows the last good copy, its size, and what's kept by night,
and a banner at its top is red while no good copy is confirmed, and orange once the last is over 36 h old or a later
one failed (with why).

**Troubleshooting.** The commands in `cli.py` that read the data run inside the container, where it is (`/data`), from
the checkout whose `.env` names the compose files. On the server:

    cd bouldermesh
    docker compose exec -T bouldermesh python3 cli.py site-health           # the last day for visitors, in a few lines (below)
    docker compose exec -T bouldermesh python3 cli.py client-errors -n 50   # what failed in visitors' browsers, newest last
    docker compose exec -T bouldermesh python3 cli.py mesh-views --hours 24  # the meshes they've looked at lately, and how often
    docker compose exec -T bouldermesh python3 cli.py mesh-ratings          # how they rated meshes, and their comments
    docker compose exec -T bouldermesh python3 cli.py script-downloads      # who fetched the worker and volunteer scripts, from where
    docker compose logs --since 2h bouldermesh | grep "browser error"         # the same, as they came, in the app's log
    docker compose exec -T bouldermesh python3 cli.py jobs                   # what a restart would interrupt now
    docker compose logs --since 2h bouldermesh                               # everything else the app logged (or journalctl -u bouldermesh)

or from your own machine, `ssh you@server 'cd bouldermesh && docker compose exec -T bouldermesh python3 cli.py client-errors'`.
A browser's report has its time, the build it was using, what failed (a mesh that wouldn't load, with its id, or an error in
the page), and the browser, but not who sent it. Each mesh shown is kept too (`data/mesh-views.jsonl`, and a "viewed mesh"
line in the log): which, how it was opened (random, climb, meshes, map, area, project, beta, link), how long it took, and its note,
such as a texture loaded smaller, but not who or with what. The requests for the mesh files don't tell you that, as browsers
and Cloudflare keep copies for an hour. The same commands work on any machine running it under Docker.

The same file also has each mesh given up on while it loaded (the page left, or another asked for), how smoothly each
moved (milliseconds a frame while turned, with the browser's graphics card), and the detail each view came to on what
device (its graphics, system and browser by kind, memory, screen), which the admin page's Site tab lists by device. The page's first view adds how long the list of
meshes took, and how long since the page opened. The server keeps its own requests from visitors that took 3 s or more
(`data/slow-requests.jsonl`, and a "slow:" line in the log). **`cli.py site-health`** sums up all of it for the last day:
how long meshes took, those given up on, views that moved badly, the 3D view lost to the graphics card, errors (new ones
marked) and slow requests. Each report names the page's own build (its script's hash); one from a page older than the
one served, a tab left open across a deploy, is marked old, and the summary lists those apart. With ntfy set up, the admin page's "each morning" box sends the same to your phone at 16:00 UTC.

Each time the page opens in a browser is kept in `data/page-views.jsonl`: roughly where from, as Cloudflare's visitor
location headers place the address (country, region, city, and its point to ~10 km), the site that linked there (its host),
and whether the browser had opened it before; not the address or the browser. The admin page's Site tab maps them over the
last day, week or month, and the daily summary starts with their count.

## The admin page

A separate page, on port 36184, sets what the main site shows and where its reconstructions run. It
listens only on this machine's loopback address unless `.env` says otherwise, and never on every address:

    ADMIN_BIND=10.0.0.5                         # this machine's LAN address, to reach it from the LAN
    BOULDERMESH_SECRETS_KEY=...                 # to save credentials on it (see below)
    ADMIN_PASSWORD=...                          # optional: then it asks for user "admin" and this password

Then `docker compose up -d` and open `http://10.0.0.5:36184`, or press *Admin* at the top of the main page,
which editors see. Where the browser can't reach it, *Admin* shows how to forward its port over SSH instead:
`ssh -N -L 36184:127.0.0.1:36184 you@server`, then `http://localhost:36184`. `ADMIN_SSH=you@203.0.113.7`
in `.env` fills in the address (behind Cloudflare, the server's own, not the site's name). Anyone who can
reach it can change settings, so keep it off public addresses (it refuses to start on one). It refuses
changes sent by other sites' pages, and requests naming a host that isn't an address or a LAN name
(`ADMIN_HOSTNAMES` adds names).

**Work in the background.** The Status tab has a bar for each kind of work going on or waiting: meshes' copies for viewing,
textures packed tighter, beta, climbs' lines, pictures, sizes, skylines, scenery, photos from uploaded videos, and each pass over
every mesh, as after a change or a restart. Each says how many are done of how many, how many failed, what it's on, what it waits
for, and roughly how long is left; what finished in the last day is listed below. Meshing and harvests show on their projects and areas.

**What the site shows.** "Free to copy" means public domain, CC0, or a Creative Commons licence without
No Derivatives, or your own uploads ([content_rights.md](content_rights.md) has why).
- *Mesh textures*: all of them; or only those made from photos free to copy, with a version of each
  other mesh coloured from only those photos where *Make textures from only the photos free to copy*
  has made one (else plain grey); or none. Hidden textures aren't served at all, and meshes come without them.
- *Source photos and video frames*: all; or those free to copy, with only links to the rest, whose copies
  here aren't served; or only those free to copy.
- *The map opens around a boulder this many km across*: its narrower side, when it opens on a mesh (1 by default).
- *Meshes of at least this many faces have their textures packed tighter* (300,000 by default since Dec 5, 2026, 2M before; 0: none): the same pixels on
  every face in about a quarter less of a phone's graphics memory, done on machines that connect here; the box beside
  *Texture again* packs any meshes you name. Each mesh's `texrepack.log` says how it went, and its old textures are
  kept in `texture-before/`.
- *The "?" tab's Donate button goes to*: an `https://` address of yours for donations (`DONATE_URL` in `.env` starts it);
  while it's empty, the tab has no button.

The main page's **?** tab also has a form for comments and bug reports, which anyone viewing the site may send, with
or without the editing token. They're kept as plain text in `data/feedback.jsonl`, listed on the admin page under
*Comments and bug reports*, and told to your phone if notifications are on (*and when a visitor leaves a comment or
bug report*). The viewer's *Report a problem* button, beside its notes' button, opens the form as a bug report about
the mesh in view, whose id is kept with it.

Editors can also mark one bad part of a mesh (a texture seam, a hole, a blur) for fixing: in its editor (the pencil
button over the view), pick **Mark bad** and draw round the part. A box then asks what's wrong, with a few common
reasons to pick and a note, both optional. Nothing on the mesh changes. Each mark keeps the mesh's own faces inside the
line, the view as it was drawn and who marked it, in `data/marks/`. The admin page lists them under *Areas marked bad*
on its Site tab, each with a link that opens the mesh from the same view with the area lit up in pink. Tick *Dealt with*
once it's fixed.

The coloured versions are made per vertex from the photos free to copy, so they're less sharp than a
texture, and grey where none of those photos sees the rock. Meshes built before Nov 3 need rebuilding
first, as they didn't keep their cameras' lenses.

**How long meshes take.** Each mesh keeps how long it took (`timings.json` in its folder): where it was made (this
server, or which machine), each tool's time, CPU time and memory, how many photos were placed and whether VGGT placed
them, and for one another machine made, the wait for it and the time from start to finish. Its details on the main
page (ⓘ) say so, and the admin page gives medians by what made them and how many photos went in, over the last
week or all. Meshes made before Nov 10 get theirs from their job logs at startup: only their tools' times.

**Credentials** are saved encrypted with `BOULDERMESH_SECRETS_KEY`, which stays in `.env`, outside
`data/`. Make one with `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
They're never shown again. Without that key, give them as environment variables instead
(`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` in `.env`).

## Running reconstructions elsewhere

By default this server does everything. *Reconstructions at once on this server* can be raised, which
runs climbs side by side (two areas then share the workers), though most steps already use every core, or set to 0,
for a small server that only harvests: then every climb waits for another machine to mesh it. *Cores for this server's
own processing* (all by default) keeps harvests and their off-topic filter, packing meshes and finding beta here to
that many of its cores, the last ones, leaving the first for answering visitors. This server filters one harvest's
photos at a time, and the public setup holds native libraries to one thread each (`OMP_NUM_THREADS` and the like),
as two filters at once on its 2 cores spun in the kernel for hours. The admin page's *Workers* line says
what each worker is doing: each takes one area's climb at a time and harvests it here; *this server* meshes it here
too, and *remote 1*, *remote 2*, ... each hand theirs to a machine, as many as *Climbs at once meshed on other
machines*, which is how many climbs can be on their way at once (those of one boulder first, side by side, before
the next boulder's: design.md, "Funnelled"), one harvested while another is meshed, even with one
machine. *Run more on* adds up to that many machines (2 by default):

- **Machines reached over SSH**: any you keep running, with Docker (and NVIDIA's container toolkit for
  the GPU), listed as `user@host[:port]`, all reached with one private key saved as a credential.
- **AWS EC2**: instances started when there's a climb to mesh, a spot `g4dn.2xlarge` (T4 GPU, 8 cores)
  by default, from AWS's Deep Learning GPU image, no more at once than *EC2 machines at once* (1 by default). Each one is reached over SSH from this server's address
  only, and ended after *End an idle cloud machine after* minutes without work. One also ends itself
  after a while with no job running, in case this server has gone, and any left running from before a
  restart are ended. Its credentials need EC2 (run, describe and terminate instances, security groups)
  and SSM's GetParameter. *Test the connection* checks them without starting anything.
- **Machines that connect here for work**: for any this server can't reach, such as one behind a lab's firewall. On the
  machine, which needs Python 3.9, Docker you may use, and NVIDIA's container toolkit for the GPU, run the commands
  below. One without an NVIDIA GPU only filters harvests' photos and finds beta (`--tasks`, which also picks what one
  with a GPU takes), makes meshes' copies for viewing and their pictures, and on x86-64 packs big meshes' textures tighter, in a CPU image (2.9 GB, for x86-64 and
  ARM64), needing about 4 GB of memory free; meshing on a CPU alone would take hours a climb, and that image has no
  COLMAP or OpenMVS, so texturing meshes again is for machines with a GPU too (on their CPUs). Filtering and beta go only to approved machines, as what filtering keeps is what's meshed, and beta is shown to all.

      curl -O https://<site>/worker/bouldermesh_worker.py      # or worker/bouldermesh_worker.py in this repository
      python3 bouldermesh_worker.py --setup                    # Debian or Ubuntu: Docker and NVIDIA's toolkit, if missing
      python3 bouldermesh_worker.py --server https://<site> --cpus 12 --check

  `--setup` installs what's missing: Docker (Debian's or Ubuntu's own docker.io package), NVIDIA's container toolkit
  (from NVIDIA's repository) if the machine has an NVIDIA GPU with its driver, and your place in the docker group, which
  gives your account root on the machine in effect. It shows each step's commands and runs them only if you say so,
  apt asking its own question as well. It never installs a GPU driver (that needs a reboot and can clash with a CUDA you
  have: on Ubuntu, `sudo ubuntu-drivers install`), and asks before restarting Docker, saying how many containers that
  stops. Elsewhere it says what to install by hand. Started without Docker, or without the toolkit on a machine with an
  NVIDIA GPU, the script says so and stops, before registering.

  **Apple Silicon Macs, without Docker**: a container on a Mac gets no GPU, so there the script runs jobs as
  processes of its own instead, with the same commands as elsewhere (`--setup` says there's nothing to install):

      python3 bouldermesh_worker.py --server https://<site> --check

  A Mac set up anew does so unasked and remembers it; `--native` asks for it on one that has run with Docker (which
  isn't changed under its owner), and `--docker` goes back.

  It fetches the tools jobs run with once (COLMAP, OpenMVS, Python and the rest, built for Macs: 640 MB to fetch and 2.1 GB unpacked, into
  `~/.bouldermesh-worker/tools`, checked against the SHA-256 published beside them) and the jobs' code from this
  server, and then takes every kind of job but those that need an NVIDIA GPU (a capture's scenery, a
  board's holds in full detail). Climbers' bodies it makes on its own GPU (SAM 3D Body on MPS, its backbone in float32,
  held at each start to where a CUDA GPU puts SAM's sample picture's joints; on its CPU if its GPU
  won't run it), where it has 16 GB of memory and version 2 of the tools. A climb's depth maps are made on the Mac's GPU (Metal), the rest on its CPU
  (`MVS_METAL=0` in its environment keeps depth maps on the CPU too). `--cpus` and `--nice` hold it down as elsewhere;
  `--docker` goes back to Docker. No container holds such a job; each runs under a profile of macOS's own sandbox
  instead, which keeps it from reading or changing the account's files (all but its own folder, the models' cache and
  the tools), from signalling other programs and from sending Apple events. It's a fence, not a container (the job is
  otherwise a program of the account's), so it's for a server whose owner you trust; `BOULDERMESH_SANDBOX=0` runs jobs
  without it. The tools are a release of this repository
  (`.github/workflows/macos-tools.yml`, started by hand, builds and checks them, and publishes `macos-tools-v<N>` when
  asked to); a server whose machines' image isn't in GitHub's registry says where its own are with
  `BOULDERMESH_MAC_TOOLS_URL`. Raise `MAC_TOOLS` in `backend/native.py` when the build changes. A Mac that can't fetch a version
  (deployed before it's published) carries on with the tools it has, for the jobs they can do, and tries again every
  half hour; `MAC_TOOLS_OLDEST` there says from which version the jobs' code still runs.

  **EC2 machines that connect here**: with this choice, *Start an EC2 machine* (under *Machines*) starts an EC2 GPU
  instance of the AWS settings' type (or the one typed beside the button; both have a list to pick g4dn.xlarge, g4dn.2xlarge or g6.xlarge from, with the vCPUs of quota each needs) if the AWS settings' *EC2 machines at once* (1 by default) aren't already running; machines that join on their own aren't counted in it that runs this script as a service, with a
  token of its own, so it works alongside the machines you run yourself. Nothing starts or ends one by itself: it runs
  until *End now* (its climb waits for another machine) or *End after its climb* (it's given no new one, and ends once
  that's done). If AWS ends one itself, as when it takes back a spot instance, its token is revoked and your phone is
  told. *Check it could start one* is a dry run. It needs the address machines reach this server at (WORKER_URL, else VOLUNTEER_URL, else https://SITE_HOST: already so on the public setup), the AWS credentials (an IAM user's access key, with `deploy/aws-ec2-machines-policy.json` as its policy: it may end only instances tagged as these), and AWS's quota for GPU
  instances ("All G and VT Spot Instance Requests", or the on-demand one), which is 0 on a new account until you ask for
  more. It uses the region, spot, disk (at least the AMI's own and 60 GB more), AMI (AWS's Deep Learning GPU image, which has Docker and NVIDIA's toolkit),
  subnet and security group (empty: the VPC's default, as nothing needs to reach in) of the AWS settings. Its first
  climb waits for the image to download (about 18 GB).

  What they cost comes out of a balance you top up there (*Add to the balance*; less than 0 takes some away). It's
  estimated each minute from each instance's price (on-demand from AWS's price list; spot from its zone's price, looked
  up hourly), its disk and its public address, so the credentials also need `ec2:DescribeSpotPriceHistory` and
  `pricing:GetProducts`. Data sent out isn't counted (well under a cent a climb), nor anything else on the account: an
  AWS Budget is the backstop for that. One starts only with an hour of itself left. Your phone is told with a fifth of
  the last top-up left. With none left, they're given no new climb and end once theirs is done, or at once $2 past it;
  a top-up before then lets them carry on.

  **vast.ai machines that connect here**: *Rent a vast.ai machine* (under *Machines*) rents the cheapest vast.ai offer,
  on demand, with one of the GPUs listed there and within its limits (price an hour, GPU memory, memory, host
  reliability, download speed, disk, and how many at once). It needs a vast.ai account with credit, and its API key
  (made at https://cloud.vast.ai/manage-keys/) saved under *Credentials*. A vast.ai instance is itself a container, with
  no Docker inside, so it's rented with the server's image for machines and runs the worker script in it
  (`--in-image`): it takes only jobs made for that image, and once a newer one is deployed it's given no new climb and
  ends once its climb is done. One that hasn't asked for work 45 minutes after it was rented is ended, as is one vast.ai
  ends, and your phone is told. Most hosts are people's own machines, which can see the photos jobs send and the
  machine's token. What they cost comes out of a balance of their own, separate from EC2's, kept the same way, at
  vast.ai's hourly price (its disk included) and the host's price for data (about 24 GB in as it starts, then each job's
  photos in and results out); hosts charging more a TB than the limit there ($10 by default) aren't rented. *Check the
  key and the cheapest offer* rents nothing.

  The first time, it makes the machine's token, asks a name (optional) and registers it; the machine then waits under
  *Machines* (shown with this choice) for *Approve*, here or from a notification on your phone (see "Approving
  volunteers and machines" below). Or *Add machine* there shows a command with a token of the admin page's, approved
  from the start (clicking the machine in the list shows it again).

  It asks this server for a climb every 15 s over HTTPS, fetches its photos, runs the job in Docker as you, with no
  capabilities, at niceness 10, and sends the log as it goes and then the mesh. Ctrl-C gives the climb back. The
  server, token and options are remembered (in `~/.bouldermesh-worker`); `--check` only registers or checks the token and
  the room, and then, at a terminal, offers to start it by itself whenever the machine starts: as a systemd service of the
  user's own (`~/.config/systemd/user/bouldermesh-worker.service`, with lingering, so that it runs with no one logged in),
  running a copy of the script in `~/.bouldermesh-worker` with the options given that aren't remembered, and `PATH` and any
  `DOCKER_*` and `BOULDERMESH_*` variables. It says if it didn't stay up. It doesn't offer where the system's
  `deploy/bouldermesh-worker.service` (as on hal) or the user's own already starts it, nor as root or in WSL, and a run by
  hand while that service runs says so and stops, as the same token twice. On a Mac it's a launchd agent of the user's
  own instead (`~/Library/LaunchAgents/org.bouldermesh.worker.plist`), which starts at login, as Docker Desktop does, and
  logs to `~/Library/Logs/bouldermesh-worker.log`; there the room for images is checked on Docker Desktop's disk. If this server won't take its token (unknown, revoked or
  turned down), it forgets it, warns, and registers a new one, as with none, which waits for *Approve* again. When the
  server serves a newer version of the script, it replaces itself with that between jobs, never during one, and starts
  again (`--no-auto-update` stops that; the repository's own copy is left to git, so `deploy/bouldermesh-worker.service`
  runs a downloaded one, in `~/.bouldermesh-worker`; the admin page shows why a machine doesn't update). If the script is too old and can't update itself, it says so and exits with status 3, which the unit doesn't
  restart. `--forget-token` forgets the
  remembered token, and `--register` makes a new one in its place. Jobs' photos and results, and the models they download (a
  few GB), go there too, or in `--data DIR`, such as on a bigger disk. Before starting, and before each job, it checks
  there's room there for two climbs (3 GB each) and the models still to download (5.5 GB the first time; `--need-gb`
  changes that), and before pulling an image, room in Docker's storage for about four times what it has to download
  of it: its layers that the images it pulled before don't already hold, 1 GB at the least (18 GB if the registry won't
  say). The next build is mostly the same layers, so it needs room for the few MB that changed, not for all 6 GB again.
  Short of either, it gives the job back and stops, saying what's short, to the server too. Each job's folder goes when
  it's done, and an image it pulled goes once it pulls a newer one; a folder left by a run that was killed mid-job, or
  whose computer went off, goes as the script next starts, once it's a week old. It shares the machine: it takes no climb while others
  keep its GPU busier than 50% (`--busy-gpu-util`; a median over 3 min, and quiet again over 5 before it carries on), or
  while less than 12 GB of memory is free (`--need-ram-gb`; also `BOULDERMESH_NEED_RAM_GB`), taking filtering, beta and
  size jobs meanwhile while 4 GB is, and only one whose GPU
  memory fits in what's free (what VGGT may need to place 20 of its photos: 7.6-9.3 GB; 4 GB for beta or size). A GPU
  too small for VGGT in all (an 8 GB card) meshes in 4 GB free, and hands a climb back for a bigger GPU if VGGT is
  needed (about 2% of climbs). It takes only the kinds of job its GPU's memory in all could ever hold (meshing from
  7.4 GB, a scenery's splat from 7.8, beta, size and filtering from 3.9), no splat on GPUs older than compute
  capability 7.5 (a GTX 1080's 6.1), and with less than any, works on the CPU, as without a GPU (`--tasks` takes what it
  says). It reads that memory before it first asks, and at a computer's start (5 min) waits for a GPU's driver that
  doesn't answer yet, so that a service starting with it doesn't work without the GPU from then on. A machine whose
  script watches its GPU but can't say its memory is given no new job (scripts before 19 could ask before their first
  reading, and be given one of any size). Its CPU
  use is held down by `--nice` and `--cpus` instead. A climb it has started, it finishes. More than one can run on a machine
  (`deploy/bouldermesh-worker@.service`: instances `@1`, `@2`, each with its own `--home` and token, sharing `--data`): their
  jobs' GPU steps take turns by a lock file in `--data` (`backend/gputurn.py`), a job waiting for the other's step rather
  than running the GPU out of memory, and none holds back for another's use of the GPU. It tells this server why it's
  held back, which keeps each machine's state as it changes (working, idle, held back, awaiting approval, offline once
  it stops asking for 2 min) and logs each change: *Machines* on the admin page shows each one's now and for how long,
  its share of the last day and week in each, and the latest changes, and a climb waiting for held-back machines says
  why in its log. An idle machine's state says what this server is doing instead (areas harvesting, climbs harvested
  and waiting for the rest of their boulder's, beta waiting for videos). Every job is kept in `machine_jobs` (its
  machine, task, when it was made, taken and ended, and how: done, failed, released, or gone), each ending is logged
  with how long it took and waited, and once an hour the server logs each machine's minutes in each state. Jobs run on
  the server itself (meshing, harvests, size, textures, beta) are kept in `job_runs`: when each was queued, started and
  ended, and how; and each area's climb keeps when its latest go started and ended, which the Areas tab shows by it. The script
  keeps its own record in `usage.jsonl` in `~/.bouldermesh-worker` (each job, and each change between working, waiting
  for climbs and held back), and logs once an hour how the hour went. Its other options: `--gpu auto|all|cdi|none` (`auto` gives the GPU
  as a CDI device where Docker has CDI on, which `--setup` offers to switch on, and else by `--gpus all`, with a warning
  under systemd's cgroup driver: there a running job loses a GPU given by `--gpus` whenever systemd reloads its units,
  such as on a package upgrade, and keeps a CDI device), `--docker-arg=--memory=64g` (repeatable), and `--image-prefix ghcr.io/<owner>/`
  to refuse any other image, should the server be taken over. The public setup's Caddy passes `/worker/` to a port that
  answers only that (`WORKER_PORT`, 47614); elsewhere, publish that port to where the machines are. With
  *Reconstructions at once on this server* at 0, finding beta and finding a mesh's size go to these machines too: a
  mesh's files, its placed photos and masks, and for beta its videos from the cache, cut to the minutes beta looks through
  (*Minutes of each video beta looks through*, 30 by default), or whole where it looks from further in
  (they never ask YouTube themselves). One waiting for a machine is tried again once one is there.
- **Seeing what a machine is doing** (script 20 on): as it starts, it sends what nvidia-smi says of its GPU (each card's
  name, memory in all, used and free, use, driver and CUDA version, and any error), which *Machines* shows under its
  name, in orange what nvidia-smi couldn't read. Its *Diagnostics* button asks for more, which the machine sends
  within a minute while it waits for work, or with its next lines of a job's log: what it's doing and for how long
  (fetching a job's photos, pulling an image, running a job, sending results, with bytes done), nvidia-smi's view
  again and its last GPU readings, Docker's version, its `bmw-` containers and boulderme.sh's images, free room and
  memory, how much each of its own folders takes, its last 150 lines of log, a running job's last lines, and its
  service's journal. *Show* puts the last ones below the list. That set is the script's own: the server can't name a
  command for a machine to run. `--no-diagnostics` (remembered) answers every ask with only that its owner turned them
  off.
- **A machine that can't run its jobs**: one that gives a job back says why (no room for the image, Docker wouldn't
  start it, its files wouldn't come), and one whose script stops itself says why as it goes. *Machines* shows that as
  its state (*idle: gave back ...*, *offline: its script stopped: ...*) in place of *working*, the job's own log has
  it, and so does *Work done again*.
  - Three jobs given back in a row, with none finished between, and it's given nothing for 30 minutes (*held back*),
    then tried with one job at a time, until one finishes.
  - Its row then says *can't run jobs*, with the reason and for how long, until it finishes a job. Your phone is told
    once as that starts, again if it's still so a day later, and once when it's over.
  - Its diagnostics are asked for by themselves as that's told, so *Show* has its own log of the moment: that's where
    the reason is for a script from before Dec 23, 2026, which gives jobs back without saying why.

Machines run the same commit as this server, in its GPU build (torch's CUDA libraries, for VGGT), which they pull from a
registry. `deploy/build.sh` names both builds for GitHub's by their commit: `ghcr.io/<owner>/bouldermesh:<commit>` for
the server, and `:<commit>-gpu` for machines (`REGISTRY` for another registry). `deploy/ship.sh` pushes them there, and
as `:latest` and `:latest-gpu`, before the server gets its own, and `:<commit>-cpu` (`:latest-cpu`), which machines
without a GPU are given. Left empty, *Docker image the machines run* is then the
GPU build of the commit the server runs, so each ship moves the machines with it, and a machine that has an older build pulls the new one
by its new name; the admin page shows which. Pushing to GitHub's registry needs gh's token to be allowed to write packages
(`gh auth refresh -h github.com -s write:packages`, once); ship.sh logs in with it for the push only. The package starts
private: make it public in its settings on GitHub (*Change visibility*), or `docker login` wherever it's pulled. Naming
an image on the admin page instead pins the machines to it, as for a private image on ECR, which works with an
*Instance profile* that may pull it. Each climb's photos and people masks go to the machine, and the mesh, its cameras and
the masks come back. Harvesting stays here. A climb whose machine can't be had or is lost waits, rather
than failing, and that worker tries again in 5 minutes. Its area's card says so: which kind of machine it waits for
(one that connects here, one reached over SSH, or an AWS instance), to mesh which climb or boulder, since when, why,
when it tries again, and for machines that connect here, when one last asked for work. design.md has what offloading costs and saves.
The AWS side has been tested against stand-ins for AWS, not against AWS itself.

## Volunteers fetching YouTube videos

YouTube refuses a server's downloads after a while (a cloud server's at once), so people can lend their computers to
fetch videos from their own addresses, slowly. Their script makes its own token, asks their name (optional), and
registers it; they then wait under *Volunteers* on the admin page for *Approve* (see "Approving volunteers and machines"
below). A token this server won't take, as one revoked or turned down, the script forgets, saying so, and registers a
new one, which waits for approval again; `--forget-token` forgets it by hand. Or *Add volunteer* there shows a token, approved from the start, and the command to give them. `https://<site>/volunteer/`, which the main page's *Volunteer* button opens wherever this
server answers volunteers, has four ways to help, as buttons. *Collect videos* has the script and says what it does.
*Compute meshes* has the machines' script (above), what a computer needs for it (an NVIDIA GPU or an Apple Silicon
Mac), and that its `--check` offers to start it with the computer. *Compute helper* runs the smaller jobs around the
meshes on any computer's processor. *Data collection* is how to test the phone apps with an account. The video script needs Python 3.8 and
installs yt-dlp and Deno in `~/.bouldermesh-volunteer` (with uv's Python 3.12 there, under a Python older than yt-dlp's
3.11), and on first run explains the costs (YouTube's terms, and the
bot check their whole network may get) and asks them to agree. [volunteers.md](volunteers.md) has every step, for
volunteers and for connecting the public site to whichever server harvests.

- **What they fetch:** only YouTube ids and search words this server gives them, one thing at a time: at most 15 videos
  an hour, spread over it, and 200 a day for each volunteer and each address (less, on the admin page), and apart from
  those 30 searches or channels an hour and 200 a day, each at least 8-15 s after the last; resting 1, 2, 4 then 8
  hours when YouTube refuses them. What's wanted goes in turn: regular areas' and people's harvests first, then
  low-priority areas' harvests, then beta and the rest (beta waiting 2 days goes before low-priority areas'), oldest
  first within each: only a harvest's videos can go into a mesh, and beta only uses those already in one. A video comes back whole (up to 1080p, no sound, 500 MB), with its details but
  nothing of theirs. It must be as long as they say, and as long as another volunteer's search listed it, if one did:
  their own word alone only catches a file gone wrong; a search, its results (kept 30 days); a channel, its description, for climbers' heights.
- **How YouTube treats them:** with each result, the script (version 5 on) says what yt-dlp warned of and how fast the
  video came. A fetch that failed as YouTube holds back (PO tokens, SABR, signature and challenge failures, formats
  missing) is *degraded*; one stopped partway (HTTP 403), or a video far slower than the volunteer's usual, *throttled*,
  and it rests an hour. The admin page's Volunteers list shows each one's state, why, its last speed and yt-dlp. Your
  phone is told (with notifications on) when one is degraded, and of a volunteer's throttles and refusals at most once
  a day: the first at once, the rest summed up a day later, though a refusal whose rest has grown to 4 h comes at once.
  A refusal's notification quotes the line that made it one (a bot check, HTTP 429). When several are degraded at once,
  which is likely YouTube changing something that a newer yt-dlp fixes, the page says so. Warnings when a fetch worked
  are only noted. Every task's outcome is kept for 180 days (`youtube_log` in `data/volunteers.sqlite`: when, who,
  which task, worked or throttled, refused, degraded or failed, the line that said so, yt-dlp's version and the speed),
  and *How YouTube treated them* under the list sums the last 7 days up by yt-dlp version and volunteer (nightlies
  tagged), and by day, with the latest troubles: what shows whether a yt-dlp build helps.
- **Which yt-dlp:** the scripts (version 11 on) install yt-dlp's nightly builds, which follow YouTube's changes days or
  weeks before a release does, and update them daily. The admin page's Volunteers section switches them to stable, to
  roll back (`volunteers.yt_dlp`); each script switches at its next ask for work.
- **PO tokens:** scripts 13 and 14 installed [bgutil-ytdlp-pot-provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider) for YouTube's "proof of origin" tokens; script
  15 removes it again, as tokens didn't stop the 403s, and with the mweb client made them three times as common
  (design.md, "PO tokens and mweb didn't help"). *How YouTube treated them* still shows the rows from then.
- **Trials (A/B tests):** the menu beside a volunteer's YouTube health puts it in one of `TRIALS` (backend/volunteers.py),
  which its script (version 14 on) runs from its next ask for work; *How YouTube treated them* then keeps its tasks in
  rows of their own, tagged with the trial. A trial may set only what the script allows (its `TRIAL_KEYS`, checked
  there): today `player_client`, yt-dlp's YouTube clients for videos and their details. There are none now (the mweb
  trial ended on Nov 18); the menu shows when there are. A new kind of setting needs a new script version.
- **An area's climbs wait for them:** a climb whose harvest asked volunteers for a search or videos has what they
  fetched added once it's come, and is meshed once, rather than meshed without them first. It waits for as long as
  anything is still coming, with no time limit: only a video failing for good, or cancelled on the admin page, lets it
  be meshed without. A climb being made again
  (its old mesh remade, say) waits too, and a boulder isn't meshed while videos are coming for any climb on it, whatever
  that climb's state. One held longer than the admin page's alert time (2 h) is said on the phone, and again at 6,
  12 and 24 h and each day after; the admin page lists what's held now, and the day's summary how long holds lasted. Volunteers are given one boulder's videos before the next's, the one waiting longest
  first, so that two waiting boulders don't share them out and both wait. Adding keeps the photos it had (asking for them back from the
  backup first, if they were offloaded, and waiting for them as for a machine): only YouTube is looked at, videos framed
  before aren't framed again, and the filter judges only the new frames.
- **What's asked of them:** with *Fetch videos from YouTube* at its default, videos a harvest or finding beta couldn't
  have because YouTube is refusing this server, once there's a volunteer. *Fetch the videos and searches harvests went without* asks
  for earlier ones too, and *Fetch videos' missing details* for licences never read. A climb has its videos added once
  they've come: an area's as *add what volunteers fetched and rebuild*, which a finished area runs by itself and a stopped
  one when it's started. A climb with no harvest before is harvested from scratch. *Only through volunteers* is for a cloud server, which shouldn't ask YouTube itself at all.
- **Fetched videos** are kept (`data/cache/videos`, up to `VIDEO_CACHE_GB`, 50 by default and 10 in the public setup)
  for finding beta and harvesting again, so YouTube isn't asked for one twice; this server's own downloads too. The
  server never deletes one by itself: past `VIDEO_CACHE_GB` (or the data's cap) those nothing needs any more
  (`videos_done()`: their climbs harvested and meshed, and beta found in them) are offloaded to the backup, the least
  recently used first, and asked back if wanted again; one still needed stays past it. The backup keeps them for good;
  deleting the oldest is by hand (*Backups*, below). A video volunteers are asked for that the backup keeps in its
  `archive/` (one this server deleted before it kept them all) is asked of the backup instead: its run every 5 min sends
  it back, and volunteers are given it only if that hasn't come within 6 hours.

Volunteers reach the public site's `/volunteer/`, which Caddy passes to a port that answers nothing else (`VOLUNTEER_PORT`,
47613 in Compose, on loopback only). By default that's the public server's own app, which harvests, with its meshes made
by machines that connect to it for work (above; volunteers.md, "The public server harvests", has every step). The other
way, while another machine harvests (as hal did until Nov 10, 2026), `deploy/volunteer-tunnel.service` there keeps an SSH connection to the public
server that brings `/volunteer/` back to it, through a socket in the public server's `data/tunnel/`. It runs with no one
logged in, so it has a key of its own, with no passphrase, which the public server takes for forwarding only:

- on the harvesting machine, make it: `ssh-keygen -t ed25519 -C 'volunteer tunnel' -f ~/.ssh/bouldermesh_tunnel`, with
  an empty passphrase;
- on the public server, add its `.pub` to `~/.ssh/authorized_keys` as a line starting
  `restrict,port-forwarding,command="/bin/false" `, put `StreamLocalBindUnlink yes` in
  `/etc/ssh/sshd_config.d/20-tunnel.conf` and reload sshd, so a socket left from a dropped connection is replaced, and
  `mkdir -p ~/bouldermesh/data/tunnel` before Caddy is restarted, so that folder is yours rather than Docker's.

Then install the unit (its first lines say how), put `VOLUNTEER_UPSTREAM=unix//run/bm-tunnel/volunteer.sock` in the public
server's `.env` and restart it, and put `VOLUNTEER_URL=https://<site>` in the harvesting machine's `.env`, for the command
the admin page gives. Each server keeps its volunteers in `data/volunteers.sqlite`, which `deploy/ship.sh` doesn't send.

## Approving volunteers and machines

Both scripts register the token they make, and each one waits for *Approve* on the admin page (beside it in its list)
or on your phone. Until then, under *Volunteers and machines that register themselves*:
- **Volunteers waiting** may fetch, at most 3 an hour and 10 a day by default, or nothing if unticked.
- **Machines waiting** get nothing by default. Ticked, they may mesh (only that), and a climb keeps the mesh one made
  for when you approve the machine; turned down, the climb is meshed again elsewhere.
- **Approved volunteers'** limits are set there too (15 videos an hour and 200 a day at most). A volunteer has limits
  of its own only if they're chosen, when adding it or with *Limits…* in its row; otherwise the site's apply, as they
  change. Its row tags *own* limits, *their choice* when its volunteer started the script with lower ones
  (`--per-hour`, `--per-day`), and *old script* for one from before version 10, which keeps to 100 a day until it
  updates itself.
- **Registering:** at most 5 a day from one address, and 30 waiting at once, of each kind; ones never approved go after
  14 days without being heard from.
- **Revoked and turned down** volunteers and machines are hidden in their lists until *Show them*. *Forget* deletes
  those that never did any work, a day after they registered (registrations from an address are counted by them for a
  day); those that did stay, hidden, as the leaderboard credits them. A forgotten token's script is told it's unknown,
  which it treats as revoked.

**On your phone:** install the free ntfy app (Android or iOS). On the admin page, *Make new topics*, then subscribe to
the topic it shows in the app (on ntfy.sh unless you name another server). Its QR codes save typing it: on Android,
the camera's scan of the first subscribes the app; on an iPhone, the second opens the topic's page, whose address ends
in the topic's name. Then *Send a test*: its *Reply* button checks
the phone's taps reach this server, which says so in a second notification. Each registration then comes with *Approve*
and *Deny*, or after three in ten minutes, one summary of the rest. The taps go through ntfy to a second topic this
server follows, signed so that no one else can make them; but anyone who learns the first topic's name can read the
notifications, and so tap them, so keep it private, and *Make new topics* if it gets out. design.md has why.

**What accounts add:** when an account asks for a mesh of what it added, your phone is told who, the name they gave it
and when its photos were taken (UTC, and how long before the notification), with *Approve* and *Decline*: the same as
on the admin page's People. Something approved or declined there since is left alone. With `SITE_URL` set, the
notification shows one of the photos, and tapping it opens a page of them all (`/added/<id>`, open to whoever has the
id, as the photos are).

Accounts with the role *uploader* (or *moderator*, *editor* or *owner*) are pre-approved: what they add is queued as it
comes, with no notification. Unless told otherwise, approved work by users and uploaders is meshed after yours and
moderators' and editors' (which includes every area's climbs), but before old meshes made again and anything not yet approved. Ticking an
account's *Mesh next* on People meshes what it adds as the main site's *Mesh next* would, ahead of everything else:
once it's approved, or at once for those pre-approved.

**Editors and owners:** an *editor* account may change what the editing token can on the main site, but for what's
the owner's alone (`OWNER_ONLY` in server.py): deleting meshes, climbs, areas' lists or others' projects (hiding a mesh
is theirs; their own projects are only marked deleted); areas' jobs (starting one, stopping, pausing, their options,
harvesting or meshing again); a project's job retried, stopped or meshed next, and meshing a project not their own;
harvesting a climb, or meshing its boulder or group; finding beta or size; and linking climbs to meshes. Nor do they see beta others keep private, or the admin page's address. An *owner* account may do
all of it, as the token does. Neither reaches this admin page without the server's own address and password.

**Editing beta from videos:** an editor can rename a video's entry in the lists (✎; to its climber's name, say) and
hide it (from visitors, and from its climb's line), in the list over the view, which lists those with no holds found to editors too. *Holds* there lets them change a hold's role, leave a hold out, or keep one that was set aside. Tapping a hold's
ring on the rock picks out its row, and tapping its row its ring. These are kept apart from what was found
(`beta_edits.json`), so finding beta again keeps them (holds by where they are), and a rebuilt mesh takes them over. Only editors see the box to
show holds set aside.
Each video's beta is called by who climbs in it (where climbing-history.org or its description, "Climber: …", names
them) or else its uploader's (YouTube channel's current) name, or by its title: the admin page's choice, under Beta (`beta.names`), which also
names sets copied from a video and replicas of one. A channel that's mostly one person's (Breaking Beta) can be given
its climber under Channels' climbers, for its videos that name none themselves.

**Changes** (People): who changed what, newest first. Each change to a mesh's cleanup, its facing, a set of beta, a
video's beta as found, a line drawn by hand or hidden, a climb's or a mesh's name or place, which version of a mesh is current, and each approval, is
listed by whom; *every request* adds each change an editor or the owner made of any kind. *Put back* makes any of
those but an approval as it was before that change; a cleanup is put back whole, as it was then (later changes to it
go too, and can be put back from their own rows). A mesh's own files are never changed by its cleanup.

**Joining and leaving:** your phone is also told, by name, when a worker (a machine lending itself) or a downloader (a
volunteer) joins, as it starts asking for work, and leaves: its script stopped (it says goodbye, from worker script 5 and
volunteer script 6) or it hasn't been heard from for 10 minutes (a worker) or 30 (a volunteer: its script says it's still
there while it waits for its limits or rests; 26 hours for scripts before 6, which wait without a word). Not as it's
busy, held back for the GPU or memory, or resting, nor when its script restarts (back within 2 minutes). Each one is told of at most once an hour, so one that drops out and
back in is told of where it ended up, at the end of the hour; one that registered itself was told of by its registration.

**Back up, and downloads:** your phone is told when the server is back up after a restart (once the site answers): its
build, how long it took, and how long it was down if it was stopped as asked, otherwise that it wasn't (a crash or a
reboot). And when someone downloads the worker or volunteer script (not a running copy updating itself, nor a crawler),
roughly from where, with a map: at most one notification in 10 minutes (those meanwhile together after), and one a day
for an address. Every download is kept, with its address, in `data/script-downloads.jsonl` (`cli.py script-downloads`).
Where it was fetched from is what Cloudflare says, nothing looked up: CF-IPCountry alone gives the country; for the
city and a point on the map, turn on Cloudflare's *Add visitor location headers* (the site's Rules, then Settings, under
Managed Transforms). Both are on by default, under Notifications on the admin page.

**Leaderboard:** the volunteer page's *Leaderboard* (`/volunteer/leaderboard`, open to anyone) has two tables: *Videos*,
volunteers by videos fetched (and GB, searches, details), and *Compute*, computers by meshes made, beta and sizes found,
their CPU core-hours (their tools' processor time over all cores) and GPU hours in an RTX 3090's (each GPU's hours
weighed by its single-precision speed, `GPU_TFLOPS` in `backend/server.py`; a laptop's at 60% of the desktop card's).
The worker script, from version 10, measures its jobs' share of the GPU's use as they run (the GPU's utilization, sampled
every 5 s as it already was for holding back, times the job's share of the GPU memory in use, its processes found by
their container, looked at every 15 s), and says which GPU it has; meshes from before that count the time of the steps
that use a GPU, marked ≈. All from what's kept: the volunteers' finished tasks, each mesh's timings (meshes since Nov 10,
2026), and machines' jobs (beta and sizes since Nov 11). Names are shown as *Names on the public
leaderboard* on the admin page says: by default only those who registered once the scripts (from version 9) said the
name is shown there; *everyone's* shows the rest too; the others appear as anonymous.

**Cloudflare, in front:** a rate-limiting rule catches floods before they reach the server. The free plan has one, under
Security, then WAF, then *Rate limiting rules* (or *Security rules*, then a rate limiting rule, in newer dashboards):
- **If incoming requests match:** *URI Path* equals `/volunteer/api/register`, *Or* *URI Path* equals
  `/worker/api/register`; that is, `(http.request.uri.path eq "/volunteer/api/register") or (http.request.uri.path eq "/worker/api/register")`.
- **With the same characteristics:** IP.
- **When rate exceeds:** 5 requests in 10 seconds. **Then:** *Block*, for 10 seconds (the free plan's only period and
  duration). The server's own limits handle anything slower.

## Layout

    backend/server.py              HTTP server, SQLite, uploads, job worker (reconstruct + harvest)
    backend/pipeline.py            COLMAP/OpenMVS driver (single-camera and internet-collection modes) + demo fallback
    backend/occlusion.py           person masks for reconstruction
    backend/neighbours.py          neighbours for a hold capture's photos that OpenMVS pairs with none
    backend/progress.py            per-step job progress, behind the UI's progress bars
    backend/climbs/common.py       Climb/Media types, cached + rate-limited + robots-aware HTTP client
    backend/climbs/mountainproject.py, openbeta.py, kaya.py, climbinghistory.py   adapters
    backend/climbs/harvest.py      photo sources, download, provenance
    backend/climbs/youtube.py      finding climbs' videos, and climbers' heights and ape indexes in their text
    backend/provenance.py          where each mesh's photos came from, kept with the mesh
    backend/viewpoints.py          where each climb on a boulder's own mesh is seen from
    backend/bundle.py              moving boulders' meshes and their harvests from one copy of the data to another
    backend/beta.py                the holds climbers use, from their hands and feet in videos
    backend/betalines.py           a line for each climb on a mesh, along where its videos' climbers' hands went
    backend/betagoes.py            each video's goes at its climb, and the climb's start and finish from all of them
    backend/body.py                the climber's body through goes on a mesh's climbs (SAM 3D Body and a solve on the rock)
    backend/scale.py               how big a mesh is, from the people in its photos and Mountain Project's height
    backend/admin.py               the admin page's server; frontend/admin.html is the page
    backend/ground.py              the ground by a capture's mesh, from the points its phone tracked
    backend/boards.py              training boards: the boards listed, their layouts (kept in the data, not here), jobs that find footage
    backend/devshow.py             the admin page's Dev tab; deploy/show.py puts things on it
    backend/marks.py               areas of meshes editors mark as bad (the editor's Mark bad tool), kept for review
    backend/devasks.py             what the owner's tools ask of volunteers (videos, searches); deploy/ask.py asks and copies
    backend/joinmodels.py          models the mapper made apart of one boulder, joined into one before its mesh is made
    backend/flightplan.py          drone flights over a rock face: the document a flight is made of, and the plan it gives
    backend/flightgeom.py          the camera, the wall and what a drone sees, which flights are planned in
    backend/flightholds.py, flightscenery.py  a flight's close passes on holds, and its photos of what's around the rock
    backend/flightaround.py        the way all round a boulder, and over it
    backend/flightfollow.py        where the drone keeps to while following a climber
    backend/flightmesh.py          starting a flight from a mesh's own photo
    backend/flights.py             flights kept, and their approval; frontend/flight.html is their page (/flights)
    backend/topoline.py            the wall's outline and lines drawn on it, found in a photo
    backend/vendor/lightglue/      ALIKED and LightGlue (Apache 2.0, BSD 3-Clause), which joinmodels.py matches with
    backend/devintake.py           meshes made outside the queue, taken in as a project's; deploy/intake.py sends one
    backend/settings.py            the admin page's settings, and credentials kept encrypted
    backend/volunteers.py          volunteers fetching YouTube videos: their tokens, the queue, and their port
    backend/splat.py               splats of the scene around a mesh, for the viewer's Scene background (off: SPLATS=1)
    backend/glbpack.py, glbpack.mjs  compressed and simplified copies of meshes for the viewer (meshoptimizer, in vendor/)
    backend/heading.py             which way a mesh faces, for placing meshes around each other (the viewer's Nearby)
    backend/terrain.py             the ground around a place, from USGS's and IGN's lidar elevation, for Nearby
    backend/skyline.py             which way a mesh faces from the skyline in its photos, where distant mountains show
    volunteer/bouldermesh_volunteer.py  the script volunteers run
    backend/proxy_ranges.py        whether the Caddyfile's trusted proxies are still Cloudflare's
    backend/policy.py              which photos are free to copy, and what the site may show
    backend/retexture.py           colouring a mesh from only the photos free to copy
    backend/compute.py             running reconstructions on other machines, and starting and ending them
    backend/pullwork.py            machines that connect here for work: their tokens, the jobs, and their port
    backend/presence.py            telling of machines and volunteers joining and leaving, once an hour at most
    backend/registration.py        volunteers and machines registering their own tokens: names, limits, approval
    backend/notify.py              notifications on a phone through ntfy, with Approve and Deny buttons that reach back
    backend/remote_job.py          what such a machine runs
    worker/bouldermesh_worker.py   the script a machine that connects here runs
    backend/climbs/relevance.py    filter for photos substantially of the boulder
    backend/climbs/diversity.py    de-dup + view-graph diversity estimate
    backend/climbs/htmlmini.py     tiny DOM on html.parser (no bs4 needed)
    frontend/index.html            UI: the tabs (Meshes, Outdoor, Indoor, Upload, Jobs), three.js viewer, Leaflet map
    backend/captureplan.py         for the phone apps: what of a mesh to photograph, and a light copy of it to draw
    backend/phonedata.py           what the apps record in each photo, and a mesh's size and place from it
    backend/frames.py              one mesh's coordinates in another's, from the cameras they share: a capture's mesh and the one it adds to
    backend/holdtypes.py           a gym's library holds sorted into types (jug, crimp, …), and what editors said of each (hidden, deleted, its type)
    backend/gymnames.py            what OpenStreetMap calls the climbing gym at a place
    backend/gyms.py                which gym a capture is of, and a gym capture's mesh looked over: its panels, its holds, its gym's library
    backend/gymwall.py             a wall's flat panels from a mesh, and tied captures' panels put together
    backend/holdlib.py             holds cut from a mesh's panels, laid on one another at any turn, and a gym's library of them
    backend/photostrip.py          photos as the site sends them: without where they were taken, or anything else stored in them
    backend/demogym.py             a made-up gym (holds of known shape, three walls) to try the setter on
    frontend/gym.html              a gym's captures, walls and hold library, framed in the page's right side (/gym/<id>; /gyms is their list and map, in index.html)
    app/                           the phone apps (Kotlin: shared logic, Android, iPhone); not sent to the image build
    cli.py                         command-line access to the same code
    deploy/                        systemd services and an installer, the public setup's Caddyfile, and ship.sh for a public server
    data/                          created at runtime; DATA_DIR overrides

The viewer's compressed copies use [meshoptimizer](https://github.com/zeux/meshoptimizer), kept in `backend/vendor/`.

## API

With `EDIT_TOKEN` set, every POST, PATCH and DELETE needs `Authorization: Bearer <token>`; with `READ_ONLY=1`, none is
accepted. `GET /api/status` says which (`editing`: open, token or none, and `editor` for the caller).

    GET  /api/status
    GET  /api/projects · POST /api/projects {name, climb_id?} · GET|DELETE /api/projects/{id}
    POST /api/projects/{id}/photos (multipart "photos") · POST /api/projects/{id}/reconstruct
    POST /api/projects/{id}/retry                       a failed, stopped or interrupted project, from its last finished step
    POST /api/projects/{id}/stop                        its job (an area's climb in it is paused there instead)
    POST /api/projects/{id}/area {k}                    which of the areas close by its GPS it's in (its "area" choices)
    GET  /api/projects/{id}/effects                     what stopping or deleting it would do: {stop, delete: {says, blocked}}
    POST /api/projects/retry-interrupted                every project a restart interrupted
    GET  /api/jobs                                      what a restart would interrupt (jobs outside areas) or pause (areas' climbs)
    GET  /api/projects/{id}/harvest                     sources.json + diversity.json
    POST /api/projects/{id}/restore {file}              put a photo the filter rejected back
    GET  /api/meshes · POST /api/meshes (multipart "files", +name, +lat/lng, +climb_id) · PATCH|DELETE /api/meshes/{id}
    POST /api/meshes/{id}/links {climb_id, note} · DELETE /api/meshes/{id}/links/{climb_id}
    GET  /api/climbs?q=&source=&meshed=&doubtful=&multi= the newest 500, or of every climb those with each word of q (name, boulder,
                                                        area or grade), with meshes, or whose coordinates look wrong; multi: those
                                                        with more than one mesh first
    GET  /api/climbs/count · GET|PATCH|DELETE /api/climbs/{id}
    POST /api/climbs/import {url}                       one climb's MP / climbing-history.org / OpenBeta URL, or a Kaya link (recorded only) (areas
                                                        and lists of the hardest: an area's job)
    POST /api/climbs/search {q, lat, lng, radius_m}     OpenBeta live search
    POST /api/climbs/manual {...} · POST /api/climbs/kaya-export (multipart csv/json)
    POST /api/climbs/{id}/harvest {sources:[climb,google,ddg,commons,flickr,youtube], reconstruct, filter}
    POST /api/climbs/{id}/boulder                       mesh its boulder from every photo of its climbs, harvesting those never harvested
    GET  /api/campaigns · POST /api/campaigns {area, order:popularity|rating|data, start, csv, without_youtube, max_meshes, count_failures, check_new,
                                               same_photos_once, keep_better, mapper_below, mapper_more}
                                               (area: an MP area's URL or id, or a climbing-history.org list of the hardest's URL)
    POST /api/campaigns/{id}/options {without_youtube, max_meshes, count_failures, same_photos_once, keep_better, mapper_below, mapper_more}   an area listed again is taken up again
    POST /api/campaigns/{id}/start · POST /api/campaigns/{id}/stop {now} · DELETE /api/campaigns/{id}
    POST /api/campaigns/{id}/pause {source_id, paused}  pause one of its climbs (false: resume it)
    POST /api/campaigns/{id}/retry                      its failed climbs, ahead of the rest
    POST /api/campaigns/{id}/harvest-again {videos_only, then_rebuild} · POST /api/campaigns/{id}/rebuild {changed_only, skipped_only}
    POST /api/campaigns/{id}/boulders                   its boulders with more than one climb, each meshed from all their photos
    GET  /api/videos                                    every video, with the climber's size if stated
    POST /api/meshes/{id}/make-current                  go back to an older version of a rebuilt mesh
    POST /api/meshes/{id}/hide {why}                    hide it from visitors as a failure, its area climbs hidden with why ({why: null}: show it)
    POST /api/meshes/{id}/label {label}                 what an editor says it is: rock, card, landscape, ground, indoor or other (null: forget)
    GET  /api/labels                                    editors: every current mesh, its label and shape measures, for /label
    GET|POST /api/meshes/{id}/beta                      the holds found in its videos (off: beyond a reach of its climb's line; found_role: its role before the line gave it another), and those marked; POST finds them
    GET  /api/meshes/{id}/lines                         its climbs' lines: {lines: [{climb, name, grade, p, n, at, videos, agree, astray, drawn}], of: every climb it's of, climbs, pending}
    GET  /api/meshes/{id}/body                          the climbers' bodies it has: {goes: [{key, url, t0, t1, sent, climb, frames}]}
    GET  /api/meshes/{id}/body/{key}                    one go's: {url, t0, t1, mpu, size, frames: [{t, X: {joint: [x, y, z]}, hands, contact, foot}]}
    POST|DELETE /api/meshes/{id}/lines/{climb} {points: [[x, y, z]]}   a climb's line drawn by hand, from its start to its top; or gone
    POST /api/meshes/{id}/holds {holds: [{p, role}]}    the holds marked by hand, roles start, hand, finish or foot
    GET /api/account                                    who this token is, the terms as they stand, the limits
    POST /api/account/join {invite, name} · /pair/take {code}     an account from an invite; a device from a pairing code
    POST /api/account/terms {version} · /pair · /signout           with an account's token: accept the terms, a code, sign out
    GET /api/account/projects · /api/account/projects/{id}/export   what the account added and holds; one of them as a zip
    GET|POST /api/account/beta {vis, sets}              the account's sets of beta and how each shows; those listed (or all) shown as vis
    POST /api/projects/{id}/scenery · /scenery/done      a capture's frames of what's around the rock; all sent: fit its backdrop
    GET /api/submissions · POST /api/submissions/{id}/approve|decline   what accounts added, for the owner and moderators
    POST /api/meshes/{id}/beta/sets {name, climb, author, from, shared, anon}   a new set of beta: blank, or from {set} or {video}; an account's one a climb
    PATCH|DELETE /api/meshes/{id}/beta/sets/{set}       its name, climb, author, holds ([{id, p, role, r_m}]), shared or anon; or gone
    POST /api/meshes/{id}/holdkit {set | video, holds?, options?, check?}   its holds as solids to print or machine (holdsolid.options()); check: only how well the mesh shows each
    GET  /api/holdkits/{key}                            a kit: status, step, walls, holds (size, fixing, warnings, url), zip_url, services
    POST /api/holdkits/{key}/order {service: "craftcloud", holds?}   its files in a basket at a printing service: {url}
    GET  /holdkits/{key}/{file}                         a kit's file: a hold's .stl, or all of it as a .zip
    POST /api/meshes/{id}/scale                         find its size (scale.json: metres per unit, and each estimate)
    POST /api/meshes/scale-all {again}                  size every reconstructed mesh not yet sized, or all of them
    GET|POST|DELETE /api/meshes/{id}/cleanup · PATCH /api/meshes/{id}/cleanup {removed} · GET /meshes/{id}/mesh.glb?cleaned=1
    POST /api/meshes/{id}/cleanup/edit {op: cut|hide|show, faces, count, lod}  a cut, or an area hidden or shown: faces is
                                                        a bit for each face of the viewer's copy (lod), gzipped, in base64
    POST /api/meshes/{id}/cleanup/undo                  the cleanup as it was before its last change (20 are kept)
    GET  /api/meshes/{id}/sources                       each photo in the mesh: source, URL, page, credit, licence
    On the admin page's port: GET /api/admin/state · GET /api/admin/dev · GET /dev/{id}[/{file}] · POST /api/admin/settings · POST /api/admin/secrets
    POST /api/admin/actions/{test,end-nodes,retexture,machine-add,machine-revoke,volunteer-add,volunteer-revoke,
         volunteer-approve,volunteer-deny,machine-approve,machine-deny,notify-topics,notify-test,...}
    On VOLUNTEER_PORT and WORKER_PORT, with the token a script made: POST /volunteer/api/register · POST /worker/api/register {name, version, client}
    On WORKER_PORT, with a machine's token: POST /worker/api/work · GET /worker/api/jobs/{id}/input?offset=
    POST /worker/api/jobs/{id}/{log,output,done} · GET /worker/api/jobs/{id}/output (how much has come)
    GET  /api/geojson · GET /meshes/{id}/{file} · GET /photos/{pid}/{file} · GET /photos/{pid}/rejected/{file}
    GET  /meshes/{id}/{texture}?max=2048|4096|8192       a texture as a JPEG at most that many pixels across
    GET  /meshes/{id}/{glb}?lod=full|middle|preview      its copy packed for viewing, all its faces or simplified (404 until
                                                        made; GET /api/meshes says which there are, as "pack", with sizes)
    GET  /meshes/{id}/{file}?v=<version>                 kept a year (textures and splats a day) if that's the mesh's version
                                                        now (its "v" in GET /api/meshes), else not kept
    GET  /meshes/{id}/cleanup_faces.bin?lod=full|middle|preview  its cleanup's piece of each face, in that copy's order
    GET  /api/meshes/{id}/nearby?radius=50               the meshes within that many metres (5-1000), nearest first, 40 at
                                                        most: east_m, north_m, metres_per_unit, heading, pack, v each
    GET  /api/meshes/{id}/terrain?radius=50              the ground around it: {source, nx, ny, west_m, north_m (its NW
                                                        corner from the mesh), dx, dy, heights: /terrain/{key}.bin, float32
                                                        metres row by row from the NW}, or {source: null, why}
    GET  /api/meshes/{id}/heading · PATCH {deg}          which way it faces ({deg, source, detail}: its -Z axis's compass
                                                        bearing), and each way it was worked out; PATCH turns it by hand,
                                                        {"deg": null} goes back to what's worked out
    POST /api/meshes/{id}/rating {browser, rating, comment}   a visitor's rating (1 bad, 2 OK, 3 good, or null) and comment,
                                                        from anyone, as client-errors are taken (120 an hour an address): one
                                                        each per browser, replaced; mesh_ratings; `cli.py mesh-ratings`
    POST /api/mesh-views {mesh, event?, via, seconds, note?, page_seconds?, list_seconds?, left?, frames?, gpu?, build?}   a mesh a
                                                        visitor's browser showed (event shown), gave up on loading (left),
                                                        moved (frames: {n, median_ms, p95_ms, slow}), or the detail a view came
                                                        to (detail: {view, how, lod, side, gpu_mb, budget_mb, device}), as client-errors are
                                                        taken (300 in 10 min an address): kept in data/mesh-views.jsonl;
                                                        `cli.py mesh-views`, `cli.py site-health`
    POST /api/page-views {path, ref?, new?, app?, build?}   the page opened (once a load), as client-errors are taken (30 in 10
                                                        min an address): where from, by Cloudflare's headers, in data/page-views.jsonl
    POST /api/feedback {kind, message, contact?, page?, mesh?}   a comment or bug report (kind) from the "?" tab, from anyone viewing
                                                        the site (not other sites' pages; 4,000 characters, 5 an hour an
                                                        address, 200 a day in all): control and invisible characters
                                                        removed, kept in data/feedback.jsonl, and notified through ntfy
    POST /api/meshes/<id>/marks {lod?, count, faces, kind?, note?, camera?, image?}   editors: an area marked bad, as its faces in
                                                        the copy shown (as cleanup/edit takes them), kept as the mesh's own
    GET  /api/meshes/<id>/marks[/<mark>?lod=&count=]    editors: the marks on a mesh, or one, with its faces in a copy's order
    POST /api/client-errors {kind, message, mesh?, file?, page?, source?, gpu?, build?}   what failed in a visitor's browser, from anyone
                                                        viewing the site (not other sites' pages; 8 KB, 20 in 10 min an address):
                                                        kept in data/client-errors.jsonl; `python3 cli.py client-errors` lists them

    GET  /api/capture/meshes                           for the phone apps (app/FORMAT.md): the meshes a capture can add to
    GET  /api/capture/plan/<mesh>                      what of a mesh to photograph: targets (holds first), what each has so far
    GET  /api/capture/guide/<mesh>.bin                 a light copy of it, to draw over the camera
    POST /api/projects/<id>/capture {…, shots}         the record of a capture whose photos the project holds (8 MB at most)
    POST /api/projects/<id>/capture/points             the points its tracking found, as a file (4 MB at most)
    POST /api/meshes/<id>/prefer {on?}                 of a capture's mesh and the mesh it adds to, the one their climbs
                                                       open first (on: false takes the choice back: then the newest)
    GET  /api/flights · GET|POST|DELETE /api/flights/<id>   editors: drone flights; one, with its plan; POST {doc, rev}: its document as
                                                       changed (409 if it was changed since rev)
    POST /api/flights (multipart "photo", +name, or {mesh, photo?, climb?, set?})   a new one, on a photo or from a mesh's own
    GET  /api/flights/mesh/<mesh>                      the photos, lines and sets of beta one can be started from
    POST /api/flights/<id>/find {what: face|lines|trace, at?}   the wall's outline, the lines drawn on it, or the one under a tap
    POST /api/flights/<id>/approve {key} · /unapprove · /rename {name}   key: the plan's, as it was looked at
    GET  /api/flights/<id>/photo · /plan.json          its photo; the approved plan, to fly from (404 while it's a draft)
    GET  /api/gyms                                     the gyms: {gyms: [{id, name, captures, holds, full}]} (where each is, for editors only)
    GET  /api/gyms/near?lat=&lng=                      the gym a place is in, if any, with where its library is (the apps')
    GET  /api/gyms/<id>                                a gym: its captures, its walls' sections and panels, its library's holds
    GET  /api/gyms/<id>/holds/<hold>/photos            the photos a library hold is seen in, by capture, with where it is in each
    POST /api/gyms/<id>/holds {ids, state?, type?, fixed?}   editors: holds shown, hidden or deleted; their type (or auto); a volume part of the wall or not
    POST /api/projects/<id>/gym {public}               its uploader's answer to whether its new gym is a public one
    GET  /api/gyms/<id>/library                        its library as the apps take it: each hold's size, colours and whether it's known all round
    GET  /gyms/<id>/holds/<hold>.glb                   a library hold's model (metres; the wall at z = 0, +Z out of it)
    GET  /api/meshes/<id>/gym                          a gym capture's mesh's holds: which library hold each is, and where its model lies
    POST /api/gyms/<id> {name}                         rename a gym
    POST /api/gyms/<id>/again                          look all its captures' meshes over again, from an empty library
    POST /api/gyms/<id>/seen {seen}                    who may see it and its captures: owner, editors or all (the owner's to say)
    POST /api/gyms/<id>/move {project, to}             put one of its captures in another gym (to: its id) or one of its own ("new")

## Development

[design.md](design.md) has the measurements behind the relevance filter and people masking.
`python3 -m venv venv && ./venv/bin/pip install pillow numpy opencv-python-headless torch torchvision open_clip_torch xatlas`
gets every optional check ([xatlas](https://github.com/mworchel/xatlas-python) packs textures tighter); the tests also pass without them.

    python3 tests/test_parsers.py     # offline: MP/OpenBeta/Kaya parsers on fixtures
    ./venv/bin/python tests/test_flow.py   # offline: backend/flow.py's steps against the code, and README.md's diagrams made from it
    python3 tests/test_climbinghistory.py   # offline: climbing-history.org's pages and lists, a climb imported, a list meshed as an area's job
    python3 tests/test_relevance.py   # offline: relevance filter on synthetic photos, progress tracking (CLIP downloads its model)
    python3 tests/test_additions.py   # offline: photos an account adds to a climb: held, approved, added, meshed with the climb's
    python3 tests/test_meshmetrics.py # offline: the Meshes tab's numbers: distinct viewpoints, coverage round the rock
    python3 tests/test_pipeline.py    # offline: reconstruction steps with COLMAP/OpenMVS stubbed, progress parsing
    ./venv/bin/python tests/test_near_points.py # offline: points sitting on a camera dropped before OpenMVS densifies
    ./venv/bin/python tests/test_nearpairs.py   # offline: which pairs of a phone capture's photos are matched
    python3 tests/test_reconstruction.py  # offline: what a mesh keeps of its reconstruction: the model, verified pairs, no features
    python3 tests/test_vggt_place.py  # offline: which photos VGGT places, its cameras as a COLMAP model, the rounds after
    python3 tests/test_gputurn.py     # offline: jobs' GPU steps taking turns, between processes
    python3 tests/test_splat.py       # offline: splats' cameras and lenses, their file, the rock's box, photos for fitting, blobs' sides
    python3 tests/test_walksfm.py     # offline: a walk's frames placed by their own features, on a made-up room (no COLMAP run)
    python3 tests/test_campaign.py    # offline: meshing an area, with harvest and reconstruction stubbed: order, stopping, restarts, retries, boulders' meshes
    python3 tests/test_viewpoints.py  # offline: placing each climb on a boulder's mesh by its own photos
    python3 tests/test_bundle.py      # offline: moving a boulder's mesh and its harvests to another copy of the data
    python3 tests/test_diagnostics.py # offline: what's recorded when real processes fail or get killed
    python3 tests/test_meshclean.py   # offline: finding and hiding stray pieces on small GLBs, cuts and areas, undo, the cleaned download
    python3 tests/test_glbpack.py     # offline: packed and simplified copies for the viewer, and their cleanups (needs node or deno)
    ./venv/bin/python tests/test_texrepack.py   # offline: textures packed tighter with their pixels unchanged (needs xatlas)
    ./venv/bin/python tests/test_repack_jobs.py  # offline: which meshes are packed, on a stub machine, and put in place
    ./venv/bin/python tests/test_texture_jobs.py # offline: meshes textured again on a stub machine: what's sent, what's back checked and put in place, waiting, restarts
    python3 tests/test_texture_sizes.py          # offline: the list's texture pixels, square or packed tighter
    python3 tests/test_kept_beta.py              # offline: a beta job kept over a restart, its videos coming at different times
    ./venv/bin/python tests/test_copies_jobs.py  # offline: copies and pictures made on machines, and here where they can't be (needs node)
    ./venv/bin/python tests/test_bowl.py         # offline: a mesh's backdrop from its photos on a made-up scene, as a machine's job and as the server hands it out
    ./venv/bin/python tests/test_body.py         # offline: which goes get climbers' bodies, what makes one again, feet on holds, wrists' limits
    ./venv/bin/python tests/test_body_jobs.py    # offline: bodies as the server has machines make them, keeps them as lines move, and shows them
    ./venv/bin/python tests/test_effort.py       # offline: a body's balance on its holds, the forces at them, which muscles hold it
    python3 tests/test_pack_versions.py          # offline: a mesh packed again keeps its picture, unless the copy that shows changed
    python3 tests/test_background.py             # offline: the Status tab's bars, and that every thread has one or a reason not to
    python3 tests/test_worker_setup.py # offline: the worker's --setup, Docker check and offer to start by itself, on machines described
    python3 tests/test_heading.py     # offline: which way a mesh faces, from photos' compasses and Mountain Project's text, and which wins
    python3 tests/test_declination.py # offline: magnetic declination (compasses kept from magnetic north), against NOAA's test values
    python3 tests/test_sunbake.py     # offline: where the sun reaches on a mesh (the viewer's Sun), against a scene whose shadows are known
    ./venv/bin/python tests/test_delight.py  # offline: the photos' own light taken out of textures (Sun's Relit), on a made-up scene with a stand-in for the model
    python3 tests/test_terrain.py     # offline: elevation squares, with stand-ins for USGS's and IGN's services
    python3 tests/test_skyline.py     # offline: facing from a made-up skyline, and each way it gives up early
    python3 tests/test_incremental.py # offline: adding photos to a kept model: the re-solve gates, the pipeline's side
    python3 tests/test_add_default.py # offline: which remakes add to the current mesh, pools keeping placed photos, the solve or the add
    python3 tests/test_densecloud.py  # offline: a mesh's dense cloud kept and carried over to its remake
    python3 tests/test_lostsurface.py # offline: what a remake lacks of the mesh before's surface, pieces shown again
    python3 tests/test_whole.py       # offline: harvesting or meshing a climb again with its boulder or group
    python3 tests/test_abtest.py      # offline: A/B tests of COLMAP 3.9.1 against 4.2.1: options, a machine's job, the queue
    python3 tests/test_video_holds.py # offline: boulders and climbs held up by videos, the phone told, a boulder at a time, harvests before beta
    python3 tests/test_forget_videos.py # offline: deleting kept videos by hand, on the server and the backup
    python3 tests/test_archive_restore.py # offline: videos volunteers are asked for, sent back from the backup's archive instead
    python3 tests/test_restore_race.py # offline: what the backup sends back isn't taken mid-unpack; half-named photos mended
    ./venv/bin/python tests/test_tiers.py # offline: what made each mesh, what's out of date by tier, remaking a tier (needs OpenCV)
    python3 tests/test_pool_split.py  # offline: a boulder's photos not enough together: smaller pools, then each alone
    python3 tests/test_frames.py      # offline: a video's frames on made-up videos: repeats, one shot, an edit's shots, a linked moment, a long video
    python3 tests/test_kept.py        # offline: a mesh made again from its cameras as they were, what they made carried over
    python3 tests/test_textmask.py    # offline: text masked for texturing (the detector itself only if cached, or MODELS=1)
    python3 tests/test_undistort.py   # offline: undistorted photos made again sharper for texturing, and left where the mapping can't be shown to fit
    python3 tests/test_orientation.py # offline: iPhone gravity readings, and comparing them with a model's down
    python3 tests/test_scale.py       # offline: sizing people, objects and the rock on scenes built with known sizes
    python3 tests/test_youtube.py     # offline: telling a climb's videos apart, climbers' sizes in text, leaving YouTube alone when it refuses
    python3 tests/test_beta.py        # offline: cameras, rays, contacts and roles for beta; waiting out YouTube and carrying on
    python3 tests/test_betalines.py   # offline: climbs' lines from their videos' tracks: what's left out, laying them on a mesh, the holds off them
    python3 tests/test_betagoes.py    # offline: goes at a climb: who was climbing, sends, falls, cuts, spotters; a climb's start and finish
    python3 tests/test_beta_merge.py  # offline: videos merged as one in the lists of beta, split again, undone, put back; an account's own alone
    python3 tests/test_climb_lines.py # offline: lines as the server keeps them: made when asked for, and again when what they're from changes; beta as shown
    python3 tests/test_provenance.py  # offline: where each mesh's photos came from
    python3 tests/test_compute.py     # offline: running reconstructions on other machines, through stand-ins for ssh and AWS
    python3 tests/test_pullwork.py    # offline: machines that connect here for work, through the script and a stand-in for docker; registering, approval, held meshes
    python3 tests/test_native.py      # offline: a tools folder's environment for jobs without Docker, and where a site's tools are fetched from
    python3 tests/test_ec2fleet.py    # offline: EC2 machines that connect here, started and ended from the admin page, through stand-ins for AWS
    python3 tests/test_vastfleet.py   # offline: vast.ai machines the same way, through a stand-in for its API
    python3 tests/test_notify.py      # offline: ntfy notifications, their signed Approve and Deny, following the replies
    python3 tests/test_backup.py      # offline: the server's database snapshots, and deploy/backup.sh copying a stand-in server
    python3 tests/test_sitehealth.py  # offline: the daily summary of how the site went for visitors, from made-up reports
    python3 tests/test_restart.py     # offline: what visitors can see as it starts, what waits, requests finished as it stops
    python3 tests/test_fallback.py    # offline: meshes' files kept for Caddy to send while the app restarts, as the app sends them
    python3 tests/test_pacer.py       # offline: background threads waiting while visitors' requests are answered
    python3 tests/test_mesh_list.py   # offline: the kept list of meshes: fresh, older while made again, a change waited for
    python3 tests/test_dbconn.py      # offline: database connections kept for the next read, closed after a failed one
    python3 tests/test_kept_reads.py  # offline: the list of areas made from what it read last time: each kind of write shows next time
    python3 tests/test_ground.py      # offline: the ground by a capture's mesh, from its phone's tracked points
    python3 tests/test_devshow.py     # offline: the admin page's Dev tab, and what's put up on it
    python3 tests/test_marks.py       # offline: areas marked bad, from any copy, given back in another's order, ticked off
    python3 tests/test_devasks.py     # offline: asks of volunteers from the owner's tools, their statuses, and deploy/ask.py
    python3 tests/test_joinmodels.py  # offline: joining the mapper's models: the fit to ties and a surface, its gates, which meshes might join
    python3 tests/test_intake.py      # offline: a mesh made outside the queue taken in as a project's, refused or kept as older
    python3 tests/test_boards.py      # offline: a made-up board lined up with its layout from a known camera (experiments/boards)
    python3 tests/test_board_models.py  # offline: a made-up board's heights, its holds cut out by shape, and a board put together again
    python3 tests/test_board_jobs.py  # offline: the boards listed, a layout from a hold table, a job's searches and ranking, /api/boards
    python3 tests/test_board_captures.py  # offline: gym captures found to look like a made-up board, confirmed by editors, /api/boards/captures
    python3 tests/test_board_holds.py  # offline: a made-up board capture's holds matched to its layout, a MoonBoard's and a Kilter's named by their grids, shapes' models, /api/boards/shapes, a board's page (/api/boards/<family>) and its holds sorted, hidden and deleted
    python3 tests/test_admin.py       # offline: the admin page's settings, credentials and photo permissions
    python3 tests/test_capture.py     # offline: plans and guides for the phone apps, readings in photos, size and place from them, captures merged
    python3 tests/test_gyms.py        # offline: which gym a capture is of; made-up walls' panels and holds; holds found again, turned, from below
    python3 tests/test_photostrip.py  # offline: photos' metadata left out of what's sent, the picture the same to the bit
    python3 tests/test_withheld.py    # offline: what's kept from visitors and from editors (uploads in no area, a wall at home), and the made-up gym
    python3 tests/test_holdtypes.py   # offline: holds sorted into types, editors' marks, a gym's name picked from OpenStreetMap's answer
    python3 tests/test_gym_server.py  # offline: gym captures looked over by the server, the set of holds to photograph close up, /api/gyms
    python3 tests/test_grip.py        # offline: what a hand gets from holds of known shape: depth, width, lean, pull; turned records; rough and coarse meshes; what a mesher bridged
    python3 tests/test_replica.py     # offline: a made-up climb set in a made-up gym, anywhere and with only the holds on the wall; over a lip; unseen, described and part-guessed holds
    python3 tests/test_flights.py     # offline: drone flights' plans on made-up walls: coverage, limits, distances; kept, changed and approved by the server
    python3 tests/test_flightholds.py # offline: a flight's close passes on holds: directions, distances, what's said of their detail
    python3 tests/test_flightscenery.py  # offline: a flight's photos of what's around the rock: seen from several places, limits, ties
    python3 tests/test_flightaround.py  # offline: the way round made-up boulders, and between its photos, clear of them; every side seen
    python3 tests/test_flightfollow.py  # offline: following a climber: never too near them or the rock, no jumps
    python3 tests/test_flightmesh.py  # offline: a flight started from a made-up mesh's photo, whichever way up it's stored
    python3 tests/test_topoline.py    # offline: lines drawn on made-up photos found and traced, the wall's outline
    python3 tests/test_replica_server.py  # offline: a climb set in a fixture gym by the server, asked for and read as its page does; holds described by hand; some holds; sharing
    python3 tests/test_tnuts.py       # offline: T-nuts and a hold's bolt hole found in made-up photos of a wall
    python3 tests/test_holdsolid.py   # offline: holds as solids to print or machine: closed, to size, bolt and screw holes, wood smoother with no undercut, walls, coarse mesh said
    python3 tests/test_holdkit_server.py  # offline: a kit of holds asked of the server, made, read and downloaded; a check; sent to a (stood-in) printing service; old kits deleted
    python3 tests/test_api.py         # spins up the server on a free port, runs the whole flow incl. a harvest job
    python3 tests/test_public.py      # the editing token and read-only modes, other sites' pages refused, the page's policy and headers, what's served how
    python3 tests/test_links.py       # offline: the names in climbs' and boulders' links, clashes, renames, deleted meshes
    python3 tests/test_thumbs.py      # what pictures of meshes are drawn from; a real one where PLAYWRIGHT_CORE and PLAYWRIGHT_BROWSERS_PATH name a playwright-core and its browser

## Known gaps

- The Mountain Project parser and OpenBeta queries were checked against the live site and
  API on 2026-10-30, and the test fixtures mirror that markup. MP changes markup
  occasionally — `parse_route()` / `parse_area()` are the functions to adjust; OpenBeta
  surfaces the API's own error text if a field is renamed.
- No general rate limiting, only of sign-in tries, reports, comments and ratings: see "Putting it on the public
  internet".
- Google Images needs the paid-after-100/day Custom Search API; direct scraping of
  Google Images is not implemented on purpose. That API is reported as closed to new
  customers and shutting down on 2027-01-01, so it only helps with a key you already hold.
- With Docker's default user, everything in `./data` ends up owned by root.
- **What a boulder's mesh leaves out** ("A boulder's own mesh" above):
  - **A photo is in one mesh or the other, never both.** The mesh of a scene that was left out can't use photos of its
    rock that the boulder's mesh placed.
  - **A side seen only in one video** with nothing of the rest of the boulder in its frames is tied to nothing, so it
    isn't meshed, and its climb's frames of it don't count as its own: a missing mesh, rather than a wrong one.
  - **Older meshes.** Boulders' meshes made before the ties were recorded count every frame of a climb's page videos as
    its own, including frames of other boulders and of the walk in (Smoking's page video is mostly a hike up
    Cloudripper: 10 of its 91 frames are placed on Drifter's mesh, which by the ties would be 10 of 13). They also go by
    the climbs with 6 or more photos left out, and those made before 2671afe didn't try the photos the mapper left out
    against the finished model. Meshing the boulder again fixes all of that.

## Credits

- The apps find a gym climb's holds with a model trained on these datasets, from Roboflow Universe:
  [Bouldering Holds](https://universe.roboflow.com/pwals/bouldering-holds-9wavr) by pwals (CC BY 4.0),
  [Climbing Holds and Volumes](https://universe.roboflow.com/blackcreed-xpgxh/climbing-holds-and-volumes) by
  blackcreed (CC BY 4.0) and [Climbing Holds](https://universe.roboflow.com/johns-workspace-rfgwn/climbing-holds-hsnzv)
  by johns-workspace (Public Domain). CC BY 4.0: [creativecommons.org/licenses/by/4.0](https://creativecommons.org/licenses/by/4.0).
- A climber's body acting out a go is worked out with [SAM 3D Body](https://github.com/facebookresearch/sam-3d-body) by
  Meta (SAM License).
- Models of one boulder made apart are joined with [LightGlue](https://github.com/cvg/LightGlue) by Lindenberger,
  Sarlin and Pollefeys (Apache 2.0) and [ALIKED](https://github.com/Shiaoming/ALIKED) by Zhao et al. (BSD 3-Clause),
  whose code is in `backend/vendor/lightglue/`.

The apps list these at the bottom of Settings (`app/shared/.../HoldModel.kt`'s `CREDITS` and `Credits.kt`).

## Licence

boulderme.sh is under the [GNU Affero General Public License, version 3](LICENSE) only. Whoever runs a modified copy
as a service for others has to offer those users its source. Others' code kept here stays under its own licence:
`backend/vendor/` (Apache 2.0, BSD 3-Clause and MIT, as their files say), and `patches/openmvs-develop/` (OpenMVS's
AGPLv3). The model that finds people, `app/flyer/src/main/assets/yolox_nano.onnx`, is Megvii's
[YOLOX-Nano](https://github.com/Megvii-BaseDetection/YOLOX) as released (Apache 2.0).

**Commercial licences.** To use boulderme.sh in a product or service without the AGPL's terms (keeping your
changes private, for one), a commercial licence is available from its author: ask through a GitHub issue. So that
this stays possible, contributions are accepted only with permission to license them the same way.

**Additional permission under GNU AGPL version 3 section 7.** If you modify this Program, or any covered work, by
linking or combining it with [SAM 3D Body](https://github.com/facebookresearch/sam-3d-body),
[DINOv3](https://github.com/facebookresearch/dinov3) or [VGGT](https://github.com/facebookresearch/vggt) (or a
modified version of any of them, or their model weights), containing parts covered by the terms of their own licences,
the licensors of this Program grant you additional permission to convey the resulting work. Corresponding Source for a
non-source form of such a combination shall include the source code for the parts of those libraries used as well as
that of the covered work.
