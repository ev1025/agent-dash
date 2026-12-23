"""엔진 나: Blender 안에서 도는 스크립트. 인체 메시에 뼈대를 만들어 붙이고(자동 가중치) kin.py 자세로 꺾어 깊이를 렌더한다

실행(run.py가 부름):
  blender -b --factory-startup --python-exit-code 1 -P render.py -- <입력 JSON> <출력 폴더>
  blender -b --factory-startup --python-exit-code 1 -P render.py -- --serve  (표준 입력 한 줄 = {"config", "out"})
모델: 환경변수 HBM_BLEND = Human Base Meshes 묶음 .blend 경로(데이터로만 연다: 자동 실행 없음)
내는 것: <출력 폴더>/zbuf.npy(float32 시선 깊이 m, 빈 곳 inf) · render.json(입력 · 시간). 미리보기 · PNG는 run.py가 만든다
진행: 표준 출력에 "@@ " + JSON 한 줄(Blender 자신의 줄과 가르려고). 종료 코드: 0 · 1 예외 · 2 입력 오류
렌더: Cycles CPU, 표본 1 · 화소 필터 최소(가장자리가 섞이지 않은 깊이 · 마스크). GPU 장치를 켜지 않는다
"""
import json
import os
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # 이 폴더에 __pycache__를 만들지 않는다
import bpy
import numpy as np
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kin  # noqa: E402

BODY = "GEO-body_male_realistic"
EYES = (BODY + ".eye.L", BODY + ".eye.R")
LEVEL = int(os.environ.get("HBM_LEVEL", "1"))  # 다중 해상도 렌더 단계(0 ~ 3). 1이면 약 4만 면
EMPTY = 1e5  # Cycles 깊이 패스의 빈 곳(1e10)을 가르는 값


def say(obj: dict) -> None:
    print("@@ " + json.dumps(obj, allow_nan=False), flush=True)


def setup(blend: str):
    """묶음을 데이터로 열고 몸 · 눈만 남긴 뒤 뼈대를 만들어 자동 가중치로 붙인다. 한 번만"""
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    keep = {BODY, *EYES}
    bpy.data.batch_remove([o for o in bpy.data.objects if o.name not in keep])
    body = bpy.data.objects[BODY]
    for o in bpy.data.objects:
        if o.name not in scene.collection.all_objects:
            scene.collection.objects.link(o)
        o.animation_data_clear()
    body.matrix_world = Matrix.Identity(4)
    for m in body.modifiers:
        if m.type == "MULTIRES":
            m.render_levels = m.levels = min(LEVEL, m.total_levels)
    bpy.context.view_layer.update()

    arm_data = bpy.data.armatures.new("rig")
    arm = bpy.data.objects.new("rig", arm_data)
    scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for name, (_, a, b, _) in kin.RIG.items():
        eb = arm_data.edit_bones.new(name)
        eb.head, eb.tail, eb.roll = kin.mesh_point(a), kin.mesh_point(b), 0.0
    bpy.ops.object.mode_set(mode="OBJECT")
    eyes_mw = {e: bpy.data.objects[e].matrix_world.copy() for e in EYES}
    for o in bpy.data.objects:
        o.select_set(o in (body, arm))
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    if not body.vertex_groups or not any(m.type == "ARMATURE" for m in body.modifiers):
        raise RuntimeError("자동 가중치를 붙이지 못함")
    for e, mw in eyes_mw.items():  # 눈은 머리 뼈에 그대로 매단다
        eo = bpy.data.objects[e]
        eo.parent, eo.parent_type, eo.parent_bone = arm, "BONE", "head"
        bpy.context.view_layer.update()
        eo.matrix_world = mw

    cam_data = bpy.data.cameras.new("cam")
    cam = bpy.data.objects.new("cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.sensor_fit, cam_data.sensor_width = "HORIZONTAL", 36.0
    cam_data.clip_start, cam_data.clip_end = 0.05, 200.0

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    scene.cycles.max_bounces = 0
    scene.cycles.filter_width = 0.01  # 화소 가운데 한 광선: 깊이 · 마스크가 섞이지 않음
    scene.render.film_transparent = True
    scene.render.resolution_percentage = 100
    scene.render.use_persistent_data = True
    scene.view_settings.view_transform = "Standard"
    vl = scene.view_layers[0]
    vl.use_pass_z = True
    scene.use_nodes = True
    tree = scene.node_tree
    tree.nodes.clear()
    rl, comp = tree.nodes.new("CompositorNodeRLayers"), tree.nodes.new("CompositorNodeComposite")
    tree.links.new(rl.outputs["Depth"], comp.inputs[0])  # 합성 결과 = 깊이 -> 32비트 EXR로 쓴 뒤 다시 읽는다
    im = scene.render.image_settings
    im.file_format, im.color_depth, im.color_mode, im.exr_codec = "OPEN_EXR", "32", "RGB", "NONE"
    return scene, arm, cam


def render(scene, arm, cam, cfg_path: str, out: Path) -> dict:
    t0 = time.perf_counter()
    inp, _ = kin.normalize(json.loads(Path(cfg_path).read_text(encoding="utf-8")))
    P = kin.pose(inp)
    for name, pb in arm.pose.bones.items():
        A, p = kin.bone_world(P, name)
        Rb = np.array(arm.data.bones[name].matrix_local.to_3x3())
        M = np.eye(4)
        M[:3, :3], M[:3, 3] = A @ Rb, p
        pb.matrix = Matrix(M.tolist())  # 부모 없는 뼈라 아마추어 공간 = 세계
    c = kin.camera(inp, P)
    n = inp["n"]
    M = np.eye(4)
    M[:3, :3] = np.stack([c["R"][0], -c["R"][1], -c["R"][2]], 1)  # Blender 카메라: x 오른쪽 · y 위 · -z 시선
    M[:3, 3] = c["pos"]
    cam.matrix_world = Matrix(M.tolist())
    cam.data.lens = c["f"] * cam.data.sensor_width / n
    scene.render.resolution_x = scene.render.resolution_y = n
    say({"progress": 0.4, "msg": "자세 · 카메라"})
    t1 = time.perf_counter()
    out.mkdir(parents=True, exist_ok=True)
    exr = out / "zbuf.exr"
    scene.render.filepath = str(exr)
    bpy.ops.render.render(write_still=True)  # 화면 없는 실행에서는 Viewer · Render Result 화소를 읽을 수 없다
    img = bpy.data.images.load(str(exr))
    img.colorspace_settings.is_data = True
    px = np.empty(img.size[0] * img.size[1] * img.channels, np.float32)
    img.pixels.foreach_get(px)
    z = px.reshape(img.size[1], img.size[0], img.channels)[::-1, :, 0].copy()  # 아래에서 위로 쌓인 줄을 뒤집음
    bpy.data.images.remove(img)
    exr.unlink()
    if z.shape != (n, n):
        raise RuntimeError(f"깊이 크기가 다름: {z.shape}")
    z[z > EMPTY] = np.inf
    t2 = time.perf_counter()
    np.save(out / "zbuf.npy", z)
    info = {"input": inp, "level": LEVEL, "blender": bpy.app.version_string,
            "ms": {"pose": round((t1 - t0) * 1000), "render": round((t2 - t1) * 1000),
                   "total": round((time.perf_counter() - t0) * 1000)}}
    (out / "render.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8", newline="\n")
    return info


def main() -> int:
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    blend = os.environ.get("HBM_BLEND", "")
    if not Path(blend).is_file():
        print("모델 파일이 없습니다: 환경변수 HBM_BLEND", file=sys.stderr)
        return 2
    t = time.perf_counter()
    scene, arm, cam = setup(blend)
    say({"progress": 0.3, "msg": "모델 · 뼈대 준비", "ms": round((time.perf_counter() - t) * 1000)})
    if args == ["--serve"]:
        for line in sys.stdin:
            if not line.strip():
                continue
            try:
                req = json.loads(line)
                info = render(scene, arm, cam, req["config"], Path(req["out"]))
                say({"done": req["out"], "ms": info["ms"]})
            except (ValueError, KeyError, OSError) as e:
                say({"error": str(e)})
        return 0
    if len(args) != 2:
        print("쓰는 법: -- <입력 JSON> <출력 폴더> 또는 -- --serve", file=sys.stderr)
        return 2
    try:
        render(scene, arm, cam, args[0], Path(args[1]))
    except ValueError as e:  # 입력 오류(JSON 포함)
        print(f"입력 오류: {e}", file=sys.stderr)
        return 2
    say({"progress": 0.8, "msg": "렌더 끝"})
    return 0


code = main()
if code:
    sys.stdout.flush()
    os._exit(code)  # Blender가 SystemExit 코드를 그대로 넘기는지에 기대지 않는다
