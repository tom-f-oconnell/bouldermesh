"""How boulderme.sh's work fits together, as data: each larger step, the models in it, what it hands on to which
step, and what starts it (buttons, and what makes it run again, when). README.md's diagrams of it are made from this
(render()), and tests/test_flow.py keeps the two in step with the code: every function, constant, button, admin
action and machine task named here must exist, every machine task and every module that loads a model must be
named here, and README.md must hold what render() makes now. It makes README.md's table of contents too
(contents()), from its headings.

    python3 backend/flow.py --write     README.md's diagrams and tables of contents (design.md's too) made again
    python3 backend/flow.py             what they'd be, printed

A reference ("ref") is a module and a name in it as backend/ has them ("server.queue_pack", "beta.POSE",
"climbs.relevance.run_filter", "body.Sam"): checked as source, without importing anything.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
TOC_ONLY = [ROOT / "design.md"]      # other docs given a table of contents the same way
BEGIN, END = "<!-- flow: made by backend/flow.py from its STEPS; edit there, then: python3 backend/flow.py --write -->", "<!-- /flow -->"
TOC_BEGIN, TOC_END = "<!-- contents: made by backend/flow.py from the headings; python3 backend/flow.py --write -->", "<!-- /contents -->"


@dataclass
class Model:
    """A model a step runs (or a tool it runs, with tool=True), and the ref that names or loads it."""
    name: str
    ref: str
    tool: bool = False


@dataclass
class Button:
    """A button (or setting) that starts a step: its text, the page it's on ("admin" or "site"), a piece of that page's
    source that's there while it is, and the admin action it calls, if one does."""
    text: str
    page: str
    marker: str
    action: str | None = None


@dataclass
class Again:
    """What starts a step without a button: the event, the ref of the code that queues it on that, and how soon."""
    event: str
    ref: str
    when: str = ""


@dataclass
class Step:
    key: str
    name: str
    stage: str
    code: list[str]                 # refs of its main functions
    where: str                      # "server", "machine" (remote_job.py --task <tasks>), or "server or machine"
    models: list[Model] = field(default_factory=list)
    feeds: list[str] = field(default_factory=list)      # keys of the steps it hands on to
    writes: list[str] = field(default_factory=list)     # files it makes, beside the mesh unless said
    buttons: list[Button] = field(default_factory=list)
    again: list[Again] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)      # its remote_job.py --task names
    in_turn: bool = False           # its models run one after another, each on what the one before kept (drawn so)
    order: list[tuple[int, int, str]] = field(default_factory=list)    # else which of its models runs after which
                                    # (indices into models), with a word for how ("else": only where the first fell short)

    def steps_in(self) -> list[tuple[int, int, str]]:
        """Which of its models runs after which (order, or each after the one before, with in_turn)."""
        return [(i, i + 1, "") for i in range(len(self.models) - 1)] if self.in_turn else self.order


STAGES = {      # in order: the diagrams' groups
    "in": "Photos and videos in",
    "place": "Placing the photos",
    "mesh": "Making the mesh",
    "measure": "Measuring it",
    "view": "What the viewer loads",
    "beta": "Beta and climbers",
    "gym": "Gyms",
}

RTMPOSE = Model("RTMPose-m (Halpe26, with feet)", "beta.POSE")
YOLOX = Model("YOLOX-m person detector", "beta.POSE")
SEGFORMER = Model("SegFormer-b0 (ADE20K)", "skyline.MODEL_URL")
DEEPLAB = Model("DeepLabV3 MobileNetV3 (people)", "occlusion._load")
TEXTURING = [   # the masks added to the people masks for texturing alone, in turn, then TextureMesh (pipeline, textureagain.prepare)
    Model("limbs: RTMPose-m (Halpe26, with feet)", "pipeline.limbs_for_texturing"),
    Model("text: RapidOCR PP-OCRv3 detector", "textmask.MODEL_URL"),
    Model("sky: SegFormer-b0 (ADE20K)", "skyline.MODEL_URL"),
    Model("bars: blurred or black sides (no model)", "barmask.bars", tool=True),
    Model("OpenMVS TextureMesh", "pipeline.texture_args", tool=True),
]

STEPS = [
    # ---- photos and videos in
    Step("intake", "Harvest and uploads", "in",
         ["climbs.harvest.harvest", "server.start_upload", "server.frames_from_video", "climbs.diversity.dedupe"], "server",
         [Model("ffmpeg (frames by shot)", "climbs.harvest.extract_frames", tool=True)],
         feeds=["filter", "splat"], writes=["photos/ (project)", "sources.json", "diversity.json", "scenery/ (a capture's walk)"],
         buttons=[Button("Rebuild / Rebuild to try it", "site", "Rebuild to try it"),
                  Button("Rebuild changed / Rebuild all (an area)", "site", "Rebuild all")],
         again=[Again("an area's climbs harvested", "server.run_campaign_item", "as the area's queue gets to it"),
                Again("photos or a video uploaded", "server.start_upload", "at once")]),
    Step("filter", "Off-topic filter", "in", ["climbs.relevance.run_filter"], "server or machine",
         [Model("1. title cards: flat frames (no model)", "climbs.relevance.FLAT_MAX", tool=True),
          Model("2. CLIP ViT-B/32 (LAION-2B): a boulder at all?", "climbs.relevance.CLIP_MODEL"),
          Model("3. same rock: SIFT + RANSAC against the climb's own photos (OpenCV)", "climbs.relevance.same_rock", tool=True)],
         feeds=["masks"], writes=["relevance.json", "rejected/"], tasks=["filter"], in_turn=True,
         again=[Again("photos not yet checked", "server.clip_sweep", "every 15 min"),
                Again("before meshing", "server.clip_unchecked", "at once")]),

    # ---- placing the photos
    Step("masks", "People masks", "place", ["occlusion.write_masks"], "server or machine (with meshing)",
         [DEEPLAB], feeds=["features", "splat"], writes=["masks/<photo>.png", "masks/people.json"]),
    Step("features", "Features and matching", "place", ["pipeline._match_near"], "server or machine (with meshing)",
         [Model("COLMAP SIFT (GPU or CPU)", "pipeline.AFFINE_SIFT", tool=True), Model("COLMAP matcher (all pairs, or near pairs)", "pipeline._match_near", tool=True)],
         feeds=["mapping"], writes=["features.db.gz"], in_turn=True),
    Step("mapping", "Placing (mapping)", "place",
         ["pipeline._global_mapper", "pipeline._incremental_mapper", "pipeline._add_photos", "pipeline._use_kept"], "server or machine (with meshing)",
         [Model("COLMAP global / incremental mapper", "pipeline._global_mapper", tool=True),
          Model("VGGT-1B (where COLMAP places too few)", "vggt_place.REPO_ID")], order=[(0, 1, "else")],
         feeds=["join", "dense"], writes=["cameras.json", "reconstruction.tar.gz", "mapper.json", "models.json"],
         buttons=[Button("Remake a tier (pipeline, fallback, vggt, collapsed, new data...)", "admin", "remake-tier", "remake-tier")],
         again=[Again("new photos of a meshed boulder", "pipeline._add_photos", "at its next mesh: added to the kept model"),
                Again("a mesh made under older rules", "server.MESH_RULES", "areas remake it"),
                Again("PIPELINE_VERSION raised", "pipeline.PIPELINE_VERSION", "its tier, by the button")]),
    Step("join", "Joining split models", "place", ["joinmodels.join"], "server or machine (with meshing)",
         [Model("COLMAP model_merger (models that share photos)", "joinmodels.merge_shared", tool=True),
          Model("ALIKED features + LightGlue matcher (tied across the gap)", "joinmodels.Matcher")], order=[(0, 1, "else")],
         feeds=["dense"], writes=["join.json"],
         again=[Again("a mesh whose photos split into models that could join", "joinmodels.could_join", "the split tier, by the button")]),

    # ---- making the mesh
    Step("dense", "Depth maps and mesh", "mesh",
         ["pipeline.reconstruct_colmap_openmvs", "pipeline._densify", "pipeline._reconstruct_mesh"], "server or machine",
         [Model("OpenMVS DensifyPointCloud", "pipeline._densify", tool=True), Model("OpenMVS ReconstructMesh", "pipeline._reconstruct_mesh", tool=True)],
         feeds=["texture"], writes=["dense-cloud.bin"], in_turn=True),
    Step("texture", "Texture (first)", "mesh", ["pipeline.reconstruct_colmap_openmvs", "pipeline.limbs_for_texturing"], "server or machine",
         TEXTURING, in_turn=True,
         feeds=["lost", "cleanup", "scale", "copies", "beta", "splat"], writes=["mesh.glb", "textures", "pipeline.json", "poses.json"]),
    Step("lost", "Lost-surface check", "mesh", ["server.lost_surface", "lostsurface.compare"], "server",
         feeds=["cleanup"], writes=["lost-surface.json"],
         again=[Again("a new mesh of a boulder that had one", "server.lost_surface", "as it's made: too much lost keeps the older")]),
    Step("cleanup", "Cleanup (stray pieces)", "mesh", ["server.clean_mesh", "meshclean.clean"], "server, or machine when too big",
         feeds=["copies", "bowl", "gymlook"], writes=["cleanup.json", "cleanup_faces.bin"], tasks=["clean"],
         buttons=[Button("Hand edits of the mesh (site)", "site", "/cleanup`")],
         again=[Again("a mesh not cleaned yet", "server.clean_existing_meshes", "at start")]),

    # ---- measuring it
    Step("scale", "Size (scale)", "measure", ["server.run_scale", "scale.estimate", "scale.find_poses"], "server or machine",
         [YOLOX, RTMPOSE, Model("Faster R-CNN ResNet50 (bottles)", "scale._detector")], order=[(0, 1, "")],
         feeds=["facing", "retexture", "climbers"], writes=["scale.json", "poses.json", "objects.json"], tasks=["scale"],
         buttons=[Button("Find again (size)", "site", "/scale`")],
         again=[Again("a new mesh", "server.queue_scale", "after meshing"),
                Again("beta found (climbers' reach)", "server.run_beta", "after its beta")]),
    Step("facing", "Facing (heading, skyline)", "measure", ["server.keep_heading", "heading.compute", "skyline.check"], "server",
         [SEGFORMER], writes=["heading.json"],
         again=[Again("a new mesh", "server.keep_heading", "after meshing"),
                Again("skyline.VERSION raised", "skyline.VERSION", "the skyline queue, at start")]),
    Step("climbers", "Climbers' size factors", "measure", ["server.correct_by_climbers", "climberscale.factors"], "server",
         writes=["scale.json (corrected)", "climber_factors.json (DATA)"],
         again=[Again("a size found", "server.climbers_changed", "at once")]),

    # ---- what the viewer loads
    Step("retexture", "Texture again", "view", ["textureagain.texture_again", "server.textured_again"], "machine (or server)",
         TEXTURING, in_turn=True,
         feeds=["repack"], writes=["mesh.glb", "textures", "texture-again.log"], tasks=["texture"],
         buttons=[Button("Texture again (ids)", "admin", 'id="texagain"', "texture-again"),
                  Button("Texture again the black-patched", "admin", 'id="texblack"', "texture-again"),
                  Button("Drop: stops a queued one", "admin", "texagain-drop", "texture-again-drop")],
         again=[Again("limbmask.VERSION raised and masks would grow", "server.limbs_check", "at start, low; only if its texture would change"),
                Again("barmask.VERSION raised and bars seen", "server.bars_check", "at start, low; only if its texture would change"),
                Again("TEXTURE_VERSION raised", "pipeline.TEXTURE_VERSION", "the texture tier, by the button"),
                Again("left untextured", "server.untextured_existing", "at start")]),
    Step("repack", "Textures packed tighter", "view", ["server.run_repack", "texrepack.repack"], "machine",
         [Model("xatlas", "texrepack.repack", tool=True)], feeds=["copies"], writes=["texrepack.json", "grouped textures"], tasks=["repack"],
         buttons=[Button("Pack textures tighter", "admin", 'id="repack"', "repack")],
         again=[Again("a new or retextured mesh of viewer.repack_faces faces or more", "server.maybe_repack", "at once"),
                Again("one not packed yet", "server.repack_existing", "2 min after start")]),
    Step("copies", "Viewing copies", "view", ["server.pack_mesh", "glbpack.pack"], "machine (or server)",
         [Model("meshoptimizer (glbpack.mjs)", "glbpack.pack", tool=True)], feeds=["bake", "tiles", "thumb", "lines"],
         writes=["packed/ full, middle, preview"], tasks=["pack"],
         again=[Again("a new mesh, retexture or repack", "server.queue_pack", "at once (new mesh first)"),
                Again("no room for it here", "server.PACK_ROOM_WAIT", "15 min later")]),
    Step("bake", "Baked copies", "view", ["server.run_bake", "copybake.bake"], "machine", feeds=["relit"],
         writes=["*.baked.jpg"], tasks=["bake"],
         again=[Again("copies made", "server.queue_bake", "at once"), Again("copybake.BAKE raised", "copybake.BAKE", "4 min after start")]),
    Step("tiles", "Tiles", "view", ["server.run_tiles", "tiles.build"], "machine", feeds=["relit"], writes=["tiles/"], tasks=["tiles"],
         again=[Again("copies made or textures repacked", "server.queue_tiles", "at once"), Again("tiles.TILES raised", "tiles.TILES", "5 min after start")]),
    Step("thumb", "Picture", "view", ["server.queue_thumb", "thumbs.Renderer"], "server or machine",
         [Model("the site's own viewer, in Chromium (playwright)", "thumbs.Renderer", tool=True)], writes=["thumb/"], tasks=["thumb"],
         buttons=[Button("Use this view / Automatic view", "site", 'data-act="thumb"')],
         again=[Again("listed without one, once copies are made", "server.thumb_info", "at once; a failure hourly"),
                Again("thumbs.VERSION raised", "thumbs.VERSION", "as listed")]),
    Step("bowl", "Backdrop", "view", ["server.run_bowl", "bowl.make"], "server or machine", writes=["scene-bowl.webp", "bowl.json"], tasks=["bowl"],
         again=[Again("a new mesh", "server.queue_bowl", "soon"), Again("bowl.VERSION raised", "bowl.VERSION", "3 min after start")]),
    Step("sun", "Sun and shade", "view", ["server.sun_mesh", "sunbake.make", "sunbake.bake"], "server", writes=["packed/sun.bin.gz", "packed/sun.json"],
         buttons=[Button("Sun (the viewer's Mesh setting)", "site", 'data-view="sun"')],
         again=[Again("Sun chosen for a mesh whose light copy or cleanup has changed since", "server.sun_state", "at once")]),
    Step("relit", "Photos' own light taken out (Sun's Relit)", "view", ["server.run_delight", "delight.run"], "machine",
         [Model("the mesh drawn from a few views: its photos' cameras, and rings round it (torch, no OpenGL)", "delight.pick_views", tool=True),
          Model("Marigold-IID-Lighting: the light each view's surface is in", "delight.Model"),
          Model("shadows' edges from the views' own steps, the light's colour, and the views merged per texel", "delight.fuse", tool=True)],
         in_turn=True, writes=["packed/delit/ (a second picture of each texture shown, its light taken out; no texture is changed)"], tasks=["delight"],
         buttons=[Button("Sun offers Relit to nobody, editors or everybody", "admin", 'id="relit-to"')],
         again=[Again("Relit chosen in the viewer's Sun for a mesh with none, or whose file, tiles, baked copies or hidden pieces have changed since",
                      "server.delit_state", "at once")]),
    Step("splat", "Scenery splats (captures' walks)", "view", ["server.run_scenery", "splat.capture_task", "splat.fit_capture"], "machine",
         [Model("walk frames tied to the mesh's cameras (phone tracking)", "splat.capture_task", tool=True),
          Model("walk frames' people masks: DeepLabV3 MobileNetV3 (the photos have theirs)", "splat._walk_mask"),
          Model("the scenery alone: its frames placed by their own features (COLMAP's SIFT and bundle adjustment)", "walksfm.place", tool=True),
          Model("gsplat (Gaussian splats)", "splat.fit_capture", tool=True)], in_turn=True, writes=["scene.splat", "scene.json"], tasks=["splat"],
         again=[Again("a capture with a scenery walk", "server.queue_scenery", "after meshing"),
                Again("asked for a mesh (admin action scenery-fit)", "server.admin_scenery_fit", "ahead of the queue")]),

    # ---- beta and climbers
    Step("beta", "Beta (who climbed, where they held)", "beta", ["beta.find", "beta.analyse_video", "server.run_beta"], "server or machine",
         [YOLOX, RTMPOSE, Model("RTMDet-nano hand + RTMPose hand (close-ups)", "beta.HANDS"),
          Model("ORB matching of frames to the placed ones (OpenCV)", "beta.Matcher", tool=True)], in_turn=True,
         feeds=["lines", "scale", "crop", "replica", "holdkit"], writes=["beta.json", "beta_poses.json", "beta_<video>.seen.json.gz"], tasks=["beta"],
         buttons=[Button("Find beta / Find again (viewer)", "site", "async function findBeta"),
                  Button("Find beta in all meshes not done", "admin", 'id="beta-all"', "beta-all"),
                  Button("Find beta in all (owner's Jobs)", "site", 'id="srv-beta-all"')],
         again=[Again("a new mesh, with beta.auto on", "server.queue_beta", "after meshing"),
                Again("beta.WHO_VERSION raised, or its code changed with beta.again_old on", "server.again_wanted", "a few meshes every 2 min"),
                Again("videos back from volunteers", "server.volunteer_ready", "at once")]),
    Step("lines", "Goes and climbs' lines", "beta", ["server.make_lines", "betalines.make", "betagoes.climb"], "server",
         feeds=["bodies"], writes=["lines.json"],
         buttons=[Button("Draw or hide a climb's line (viewer)", "site", "/lines/${")],
         again=[Again("beta found", "server.want_lines", "at once"),
                Again("its key changed (versions, scale, drawn lines)", "betalines.key", "when the viewer asks"),
                Again("no room for the mesh", "server.lines_no_room", "2.5, 10, 30, 60 min, and when copies are made")]),
    Step("bodies", "Climbers' bodies", "beta", ["server.run_body", "body.make", "body.looking"], "machine",
         [Model("SAM 3D Body (DINOv3-H+ backbone), every frame on the GPU", "body.Sam"),
          Model("MHR body model (SAM 3D Body's output)", "body.SAM_FILES"),
          Model("the solve on the CPU: cameras (solvePnP), hands, feet, grips", "body.solve", tool=True)], order=[(0, 2, ""), (1, 2, "")],
         feeds=["effort"], writes=["body.json", "body-<go>.json", "sam-<go>.json.gz"], tasks=["body"],
         buttons=[Button("Bodies for every shown go", "admin", 'id="body-every"', "body-every"),
                  Button("Bodies for every shown go (owner's Jobs)", "site", 'id="srv-body-every"'),
                  Button("Make old bodies again (setting)", "admin", 'id="bodies-again-old"')],
         again=[Again("lines made", "server.queue_body", "at once"),
                Again("a go's poses re-found", "server.bodies_refound", "at once"),
                Again("its code changed with bodies.again_old on", "server.body_again_step", "hourly scan"),
                Again("full-size clips arrived", "server.volunteer_ready", "at once (waits up to 8 h for them)")]),
    Step("effort", "Muscles (effort)", "beta", ["effort.make", "server.effort_shown"], "server", writes=["effort/<go>.json"],
         buttons=[Button("Muscles (viewer)", "site", "musclebtn")]),
    Step("crop", "Climber crop of uploaded videos", "beta", ["videocrop.plan", "server.stream_worker"], "server",
         again=[Again("an uploaded video's beta", "server.crop_plans", "the streams' poll")]),
    Step("holdkit", "Holds to print or machine", "beta", ["server.make_kit", "holdsolid.make", "holdkit.write"], "server",
         [Model("the walls its holds' backs are cut for", "holdsolid.walls", tool=True),
          Model("each hold a closed solid, with its bolt's and screws' holes", "holdsolid.solid", tool=True)], in_turn=True,
         writes=["the kit: STLs, how to make them (holdkits/<key>/)"],
         buttons=[Button("Make holds… (a mesh's list of beta)", "site", "mkstart")]),

    # ---- gyms
    Step("gymlook", "Gym look-over (walls and holds)", "gym", ["server.make_gym", "gyms.run", "gyms.look"],
         "server (gyms' thread), or machine when too big",
         [Model("panels: the wall's flat planes", "gymwall.panels", tool=True),
          Model("holds: what stands out from a panel", "holdlib.Library", tool=True),
          Model("T-nuts and holds' bolt holes, in the photos", "tnuts.find", tool=True),
          Model("library: each hold matched to the gym's known ones, its model made from every sighting", "holdlib.refine", tool=True)],
         order=[(0, 1, ""), (1, 2, ""), (1, 3, "")],
         feeds=["boardlook", "shapes", "detail", "replica"], writes=["gymholds.json", "the gym's library and walls (gyms/<id>/)"], tasks=["gymlook"],
         buttons=[Button("Merge / Leave out a sighting (gym page)", "gym page", "data-merge")],
         again=[Again("a gym capture's mesh made", "server.want_gym", "after its cleanup"),
                Again("gyms.VERSION or holdlib.VERSION raised", "server.gyms_existing", "at start"),
                Again("a mesh of the gym deleted, or one it spoke for", "server.gym_forget", "at once"),
                Again("its holds meshed in full detail", "server.board_detail", "after that")]),
    Step("boardlook", "Board look-up", "gym", ["server.board_look", "boards.look"], "server (gyms' thread)",
         [Model("photos lined up with the boards' layouts (holds as spots, a lattice fitted)", "boardlineup.best_fit", tool=True)],
         feeds=["boardholds"], writes=["which board a capture is (boards' records)"],
         buttons=[Button("Confirm / Not a board (Indoor, Boards)", "site", 'data-do="confirm"')],
         again=[Again("a gym capture looked over", "server.want_board_look", "after it"),
                Again("boards.look's version raised", "server.gyms_existing", "at start")]),
    Step("boardholds", "Board holds identified", "gym", ["server.board_identify", "boardholds.identify", "boardholds.pool"],
         "server (gyms' thread)", feeds=["replica", "detail"], writes=["the board's library (boards/<family>/)"],
         again=[Again("a capture confirmed as a board", "server.board_identify", "at once"),
                Again("boardholds.VERSION raised", "server.gyms_existing", "at start")]),
    Step("shapes", "Hold shapes across gyms", "gym", ["server.gym_shapes", "holdshapes.group"], "server (gyms' thread)",
         feeds=["makers"], writes=["shapes (gyms/)"],
         again=[Again("a library's holds changed", "server.want_shapes", "after the gyms' other work")]),
    Step("replica", "A climb set in a gym (replica)", "gym", ["server.make_replica", "replica.plan"], "server",
         [Model("what a hand gets from each hold (rock and gym)", "replica.library", tool=True),
          Model("plan: which gym hold where, turned how (T-nuts if asked)", "replica.plan", tool=True)], in_turn=True,
         writes=["the plan (gyms/<id>/replicas/)"],
         buttons=[Button("Set it (replica page, from a mesh card's gym button)", "replica page", 'id="go"')]),
    Step("makers", "Hold makers' catalogue", "gym", ["server.holdmakers_worker", "holdmakers.crawl", "holdmakers.match"], "server or machine",
         [Model("DINOv2 ViT-S/14", "holdmakers.MODEL")], writes=["catalog.json", "pieces.npz"], tasks=["makers"],
         again=[Again("gyms.maker_catalogue on", "server.holdmakers_worker", "daily")]),
    Step("detail", "Hold close-up detail", "gym", ["holddetail.run"], "machine",
         [Model("RTMDet-nano hand + RTMPose hand", "beta.HANDS"), DEEPLAB, Model("OpenMVS", "holddetail.run", tool=True)],
         order=[(0, 2, ""), (1, 2, "")],
         feeds=["gymlook"], writes=["details/"], tasks=["detail"],
         again=[Again("a board's joint mesh made", "server.want_board_detail", "after it")]),
]

TEST_TASKS = {"abtest": "texture A/B tests", "texturetest": "TextureMesh timing tests"}     # machine tasks that are no step


def _id(s: str) -> str:
    return re.sub(r"\W", "_", s)


def _q(s: str) -> str:
    return '"' + s.replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;") + '"'


REPO_README = "https://github.com/tom-f-oconnell/bouldermesh"     # the repository's page, where most read it: a link to
# its own address but for the anchor only scrolls there; GitHub lets a diagram's link only replace the whole page


def stage_anchor(stage: str) -> str:
    return f"stage-{stage}"


def _title(s: "Step") -> str:
    """A step's box title: its name, and where it runs on a line of its own, so that the title isn't what makes the box
    wide (GitHub's ELK layout makes a box at least as tall as it is wide)."""
    return '"`' + s.name.replace('"', "#quot;") + "\n_" + s.where.replace('"', "#quot;") + '_`"'


def summary() -> str:
    """The steps alone in their stages, and what each hands on to: the flow at a glance, without models or triggers.
    Each step links to its stage's diagrams below (GitHub lets a diagram's links through, checked Dec 10, 2026)."""
    out = ["flowchart TB"]
    for stage, title in STAGES.items():
        out.append(f"  subgraph {_id('st_' + stage)}[{_q(title)}]")
        out += [f"    {_id(s.key)}[{_q(s.name)}]" for s in STEPS if s.stage == stage]
        out.append("  end")
    out += [f"  {_id(s.key)} --> {_id(f)}" for s in STEPS for f in s.feeds]
    out += [f'  click {_id(s.key)} href "{REPO_README}#{stage_anchor(s.stage)}" "{s.name}: its models and what starts it" _top'
            for s in STEPS]
    return "\n".join(out)


def stage_models(stage: str) -> str:
    """A stage's steps with their models inside, in the order they run, and the steps of other stages each hands on
    to or takes from, as plain boxes."""
    mine = [s for s in STEPS if s.stage == stage]
    keys = {s.key for s in mine}
    other = {f for s in mine for f in s.feeds if f not in keys} | {s.key for s in STEPS if s.key not in keys
                                                                    and keys & set(s.feeds)}
    out = ["flowchart TB"]
    for s in mine:
        if s.models:
            out.append(f"  subgraph {_id(s.key)}[{_title(s)}]")
            for i, m in enumerate(s.models):
                shape = f"[{_q(m.name)}]" if m.tool else f"([{_q(m.name)}])"
                out.append(f"    {_id(s.key)}_m{i}{shape}")
            for a, b, how in s.steps_in():
                out.append(f"    {_id(s.key)}_m{a} -->{f'|{_q(how)}|' if how else ''} {_id(s.key)}_m{b}")
            out.append("  end")
        else:
            out.append(f"  {_id(s.key)}[{_title(s)}]")
    for s in STEPS:
        if s.key in other:
            out.append(f"  {_id(s.key)}[{_q(s.name + ' (' + STAGES[s.stage] + ')')}]")
    for s in STEPS:
        for f in s.feeds:
            if s.key in keys or f in keys:
                out.append(f"  {_id(s.key)} --> {_id(f)}")
    out.append("  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030")
    out.append("  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a")
    out.append("  classDef away fill:none,stroke:#888,stroke-dasharray:4 3")
    ml = [f"{_id(s.key)}_m{i}" for s in mine for i, m in enumerate(s.models) if not m.tool]
    tools = [f"{_id(s.key)}_m{i}" for s in mine for i, m in enumerate(s.models) if m.tool]
    for names, cls in ((ml, "ml"), (tools, "tool"), ([_id(k) for k in sorted(other)], "away")):
        if names:
            out.append(f"  class {','.join(names)} {cls}")
    return "\n".join(out)


def overview() -> str:
    """The steps in their stages, each step's models inside it, and what each hands on to."""
    out = ["flowchart TB"]
    for stage, title in STAGES.items():
        out.append(f"  subgraph {_id('st_' + stage)}[{_q(title)}]")
        out.append("    direction TB")
        for s in [s for s in STEPS if s.stage == stage]:
            if s.models:
                out.append(f"    subgraph {_id(s.key)}[{_title(s)}]")
                for i, m in enumerate(s.models):
                    shape = f"[{_q(m.name)}]" if m.tool else f"([{_q(m.name)}])"
                    out.append(f"      {_id(s.key)}_m{i}{shape}")
                for a, b, how in s.steps_in():
                    out.append(f"      {_id(s.key)}_m{a} -->{f'|{_q(how)}|' if how else ''} {_id(s.key)}_m{b}")
                out.append("    end")
            else:
                out.append(f"    {_id(s.key)}[{_title(s)}]")
        out.append("  end")
    for s in STEPS:
        for f in s.feeds:
            out.append(f"  {_id(s.key)} --> {_id(f)}")
    out.append("  classDef ml fill:#e8e0f8,stroke:#7a5cc4,color:#1b1030")
    out.append("  classDef tool fill:#f4f4f4,stroke:#888,color:#1a1a1a")
    ml = [f"{_id(s.key)}_m{i}" for s in STEPS for i, m in enumerate(s.models) if not m.tool]
    if ml:
        out.append(f"  class {','.join(ml)} ml")
    tools = [f"{_id(s.key)}_m{i}" for s in STEPS for i, m in enumerate(s.models) if m.tool]
    if tools:
        out.append(f"  class {','.join(tools)} tool")
    return "\n".join(out)


def starts(stage: str) -> str:
    """A stage's steps, the buttons that start each, and what starts each again, when."""
    out = ["flowchart LR"]
    for s in [s for s in STEPS if s.stage == stage]:
        out.append(f"  {_id(s.key)}[{_q(s.name)}]")
        for i, b in enumerate(s.buttons):
            out.append(f"  {_id(s.key)}_b{i}([{_q(b.text + ' · ' + b.page)}]) --> {_id(s.key)}")
        for i, a in enumerate(s.again):
            when = f"|{_q(a.when)}|" if a.when else ""
            out.append(f"  {_id(s.key)}_a{i}{{{{{_q(a.event)}}}}} -.->{when} {_id(s.key)}")
    for s in [s for s in STEPS if s.stage == stage]:
        for f in s.feeds:
            if any(t.key == f and t.stage == stage for t in STEPS):
                out.append(f"  {_id(s.key)} ==> {_id(f)}")
    out.append("  classDef button fill:#dfeefa,stroke:#3a7bbf,color:#0d2238")
    out.append("  classDef event fill:#f2f2f2,stroke:#888,color:#1a1a1a")
    btn = [f"{_id(s.key)}_b{i}" for s in STEPS if s.stage == stage for i in range(len(s.buttons))]
    ev = [f"{_id(s.key)}_a{i}" for s in STEPS if s.stage == stage for i in range(len(s.again))]
    if btn:
        out.append(f"  class {','.join(btn)} button")
    if ev:
        out.append(f"  class {','.join(ev)} event")
    return "\n".join(out)


def table() -> str:
    rows = ["| Step | Runs on | Writes |", "|---|---|---|"]
    for s in STEPS:
        where = s.where + (f" (`--task {', '.join(s.tasks)}`)" if s.tasks else "")
        rows.append(f"| {s.name} | {where} | {', '.join(f'`{w}`' for w in s.writes) or '(in its record)'} |")
    return "\n".join(rows)


WRAP = 260     # px a label wraps at: GitHub's default (120) wraps a box's title for its size, but draws it on fewer lines,
               # leaving that room empty in the box

def _block(diagram: str, elk: bool = False) -> list[str]:
    """A diagram as a README code block; elk: laid out by ELK (GitHub's Mermaid has it), for boxes in boxes, each as big
    as what's in it (the default, dagre, left room below a step's models). The summary and the starts diagrams keep
    dagre, whose layout of them reads better."""
    return ["```mermaid", *(["---", "config:", "  layout: elk", "  flowchart:", f"    wrappingWidth: {WRAP}", "---"] if elk else []),
            diagram, "```"]


def render() -> str:
    """README.md's part made from STEPS, between BEGIN and END."""
    jump = " · ".join(f"[{title}](#{stage_anchor(stage)})" for stage, title in STAGES.items())
    parts = [BEGIN, "", '<a name="flow-summary"></a>', "", "In short (a step's box links to its stage below):", "", *_block(summary()), "",
             f"Stages: {jump}", "",
             "Each stage: first its steps with their models inside (purple: learned models; grey "
             "boxes: tools and checks without one; dashed: other stages' steps), the arrows inside a step the order its "
             "models run in (\"else\": only where the one before fell short); then what starts each step (blue: buttons "
             "and settings, on the admin page or the site; grey: what starts it again, dashed, with when).", ""]
    for stage, title in STAGES.items():
        parts += [f'<a name="{stage_anchor(stage)}"></a>', "", f"**{title}** · [↑ back to the summary](#flow-summary)", "",
                  *_block(stage_models(stage), elk=True), "", *_block(starts(stage)), ""]
    parts += ["<details>", "<summary><b>Everything in one diagram</b></summary>", "", "[↑ back to the summary](#flow-summary)",
              "", *_block(overview(), elk=True), "", "</details>", ""]
    parts += ["Where each runs (a machine: `remote_job.py --task ...`), and what it writes:", "", table(), "", END]
    return "\n".join(parts)


def _anchor(title: str, used: dict[str, int]) -> str:
    """GitHub's link to a heading: lower case, without punctuation, spaces as hyphens; -1, -2... for repeats."""
    a = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
    n = used.get(a, 0)
    used[a] = n + 1
    return a if not n else f"{a}-{n}"


def contents(text: str) -> str:
    """README.md's table of contents, from its ## and ### headings (not those in code blocks), folded away, between
    TOC_BEGIN and TOC_END."""
    lines, used, fenced = [], {}, False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        m = None if fenced else re.match(r"(#{1,3}) (.+?)\s*$", line)
        if not m:
            continue
        title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", m[2])     # a linked title's text
        anchor = _anchor(title.replace("`", ""), used)
        if len(m[1]) > 1:
            lines.append(f"{'  ' * (len(m[1]) - 2)}- [{title}](#{anchor})")
    return "\n".join([TOC_BEGIN, "<details open><summary>Contents</summary>", "", *lines, "", "</details>", TOC_END])


def made(text: str, diagrams: bool = True) -> str:
    """README.md's text (or another doc's, without diagrams) with its made parts as they'd be made now: the diagrams,
    then the table of contents."""
    if diagrams:
        a, b = text.index(BEGIN), text.index(END) + len(END)
        text = text[:a] + render() + text[b:]
    a, b = text.index(TOC_BEGIN), text.index(TOC_END) + len(TOC_END)
    return text[:a] + contents(text) + text[b:]


def write() -> list[str]:
    """Put render() and contents() in README.md in place of what's between their markers, and contents() in each of
    TOC_ONLY. Returns the names of those that changed."""
    changed = []
    for path in [README, *TOC_ONLY]:
        text = path.read_text()
        new = made(text, diagrams=path == README)
        if new != text:
            path.write_text(new)
            changed.append(path.name)
    return changed


if __name__ == "__main__":
    if "--write" in sys.argv[1:]:
        changed = write()
        print(", ".join(changed) + ": made again" if changed else "as they were")
    else:
        print(render())
