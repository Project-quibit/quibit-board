# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""ComfyUI 工作流（CU、PBC-18、PBS-52）客户端和服务器共用：规范化、检查、diff 脚本、签名的包。

这里只读写 JSON 数据，不运行工作流，也不导入 ComfyUI。
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import zipfile

from . import objects as O

FORMAT = 1
MAX_DOC = 512 * 1024                            # 一个版本的全部文本（CU-5-4）
MAX_NODES, MAX_OPS, MAX_PARAMS = 2000, 2000, 200
MAX_DEPTH = 12
FILES = ("workflow.api.json", "params.json", "requires.json")
MANIFEST = "manifest.json"
SIGN_TAG = b"quibit-cwf-1\0"

NAME = re.compile(r"[\w-]{1,64}")
_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])", re.I)
NODE_ID = re.compile(r"[A-Za-z0-9_:.-]{1,60}")
HASH = re.compile(r"[0-9a-f]{64}")
_REPO = re.compile(r"https://[A-Za-z0-9.-]+/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_ABS = re.compile(r"[A-Za-z]:[\\/]|\\\\|/[\w.-]+/|~[\\/]|file:", re.I)
_UP = re.compile(r"(^|[\\/])\.\.([\\/]|$)")
_URL = re.compile(r"\b(https?|ftp|wss?)://", re.I)
_MODEL = re.compile(r"[^\n]{1,250}\.(safetensors|sft|gguf|ckpt|pt|pt2|pth|bin|pkl|onnx)", re.I)
_SAFE_MODEL = re.compile(r".*\.(safetensors|sft|gguf)", re.I | re.S)
_SECRET_KEY = re.compile(r"(^|[_-])(api[_-]?key|access[_-]?token|auth[_-]?token|secret|password|passwd)([_-]|$)", re.I)
TYPES = ("int", "float", "str", "bool")

# ComfyUI 自带的常用节点。不在这里也没登记来源的，按自定义节点处理（CU-8-2）
CORE = set("""
KSampler KSamplerAdvanced SamplerCustom SamplerCustomAdvanced KSamplerSelect BasicScheduler KarrasScheduler ExponentialScheduler
SDTurboScheduler AlignYourStepsScheduler SplitSigmas FlipSigmas RandomNoise DisableNoise BasicGuider CFGGuider DualCFGGuider
CheckpointLoaderSimple UNETLoader CLIPLoader DualCLIPLoader TripleCLIPLoader CLIPVisionLoader VAELoader LoraLoader LoraLoaderModelOnly
ControlNetLoader DiffControlNetLoader StyleModelLoader UpscaleModelLoader HypernetworkLoader
CLIPTextEncode CLIPTextEncodeSDXL CLIPTextEncodeSDXLRefiner CLIPTextEncodeFlux CLIPSetLastLayer CLIPVisionEncode FluxGuidance
ConditioningCombine ConditioningAverage ConditioningConcat ConditioningSetArea ConditioningSetAreaPercentage ConditioningSetMask
ConditioningSetTimestepRange ConditioningZeroOut ControlNetApply ControlNetApplyAdvanced StyleModelApply unCLIPConditioning
VAEDecode VAEEncode VAEDecodeTiled VAEEncodeTiled VAEEncodeForInpaint InpaintModelConditioning SetLatentNoiseMask
EmptyLatentImage EmptySD3LatentImage LatentUpscale LatentUpscaleBy LatentFromBatch RepeatLatentBatch LatentComposite LatentBlend
LatentRotate LatentFlip LatentCrop LatentBatch LatentAdd LatentSubtract LatentMultiply LatentInterpolate SaveLatent LoadLatent
LoadImage LoadImageMask LoadImageOutput SaveImage PreviewImage SaveAnimatedWEBP SaveAnimatedPNG ImageScale ImageScaleBy
ImageScaleToTotalPixels ImageUpscaleWithModel ImageInvert ImageBatch ImagePadForOutpaint ImageCrop ImageBlend ImageBlur ImageQuantize
ImageSharpen ImageCompositeMasked EmptyImage ImageFromBatch RepeatImageBatch ImageColorToMask Canny
MaskToImage ImageToMask SolidMask InvertMask CropMask MaskComposite FeatherMask GrowMask ThresholdMask
ModelMergeSimple ModelMergeBlocks CLIPMergeSimple ModelSamplingDiscrete ModelSamplingFlux ModelSamplingSD3 ModelSamplingAuraFlow
RescaleCFG FreeU FreeU_V2 HyperTile PatchModelAddDownscale PerturbedAttentionGuidance DifferentialDiffusion
CreateVideo SaveVideo LoadVideo GetVideoComponents LoadAudio SaveAudio PreviewAudio
PrimitiveInt PrimitiveFloat PrimitiveString PrimitiveStringMultiline PrimitiveBoolean PreviewAny Note MarkdownNote
""".split())


class ComfyError(ValueError):
    """at 是出错的 diff 操作序号（从 1 数）。"""

    def __init__(self, code: str, message: str = "", **kw):
        super().__init__(code)
        self.res = {"ok": False, "error": code, **({"message": message} if message else {}), **kw}


# ------------------------------------------------------------------ 规范化

def canon(x) -> str:
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def sha(text) -> str:
    return hashlib.sha256(text.encode("utf-8") if isinstance(text, str) else text).hexdigest()


def loads(text):
    """严格读 JSON：重复的键、NaN、过大、过深、坏字符都拒绝。"""
    def pairs(p):
        d = dict(p)
        if len(d) != len(p):
            raise ValueError("duplicate key")
        return d

    def const(c):
        raise ValueError(c)
    try:
        if isinstance(text, (bytes, bytearray)):
            text = bytes(text).decode("utf-8-sig")
        if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_DOC:
            raise ComfyError("too_big", f"文件超过 {MAX_DOC // 1024} KB")
        x = json.loads(text, object_pairs_hook=pairs, parse_constant=const)
        _depth(x)
        canon(x).encode("utf-8")
        return x
    except ComfyError:
        raise
    except (ValueError, RecursionError) as e:
        raise ComfyError("bad_json", f"不是合格的 JSON：{e}") from None


def _depth(x, n=0):
    if n > MAX_DEPTH:
        raise ValueError("too deep")
    for v in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
        _depth(v, n + 1)


def good_name(name) -> bool:
    return isinstance(name, str) and bool(NAME.fullmatch(name)) and not _RESERVED.fullmatch(name)


def is_link(v) -> bool:
    return isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and type(v[1]) is int


def same(a, b) -> bool:
    return canon(a) == canon(b)                   # 免得 True == 1、1 == 1.0


def state_hash(workflow: dict, params: dict) -> str:
    return sha(canon({"params": params, "workflow": workflow}))


def _text(v, limit=200) -> bool:
    return isinstance(v, str) and 0 < len(v) <= limit and v.isprintable()


def workflow_of(x) -> dict:
    """核对 API 格式的节点图，只留 class_type、inputs 和标题。"""
    if isinstance(x, dict) and isinstance(x.get("nodes"), list):
        raise ComfyError("ui_format", "这是界面格式。请在 ComfyUI 里用「导出（API）」导出后再导入")
    if isinstance(x, dict) and isinstance(x.get("prompt"), dict) and "class_type" not in x["prompt"]:
        x = x["prompt"]                           # /prompt 请求体的外壳；其他字段（可能带 Key）丢掉
    if not isinstance(x, dict) or len(x) > MAX_NODES:
        raise ComfyError("bad_workflow", f"不是 API 格式的节点图，或超过 {MAX_NODES} 个节点")
    out = {}
    for k, n in x.items():
        if not NODE_ID.fullmatch(k) or not isinstance(n, dict) or not _text(n.get("class_type")) or not isinstance(n.get("inputs", {}), dict):
            raise ComfyError("bad_node", f"节点 {k[:60]} 的格式不对", node=k[:60])
        if not all(_text(i) for i in n.get("inputs", {})):
            raise ComfyError("bad_node", f"节点 {k} 的输入名不对", node=k)
        out[k] = {"class_type": n["class_type"], "inputs": n.get("inputs", {})}
        meta = n.get("_meta")
        if isinstance(meta, dict) and _text(meta.get("title")):
            out[k]["_meta"] = {"title": meta["title"]}
    return out


def param_of(p) -> dict:
    ok = (isinstance(p, dict) and {"node", "input", "type"} <= set(p) <= {"node", "input", "type", "min", "max", "label"}
          and isinstance(p["node"], str) and _text(p["input"]) and p["type"] in TYPES
          and ("label" not in p or _text(p["label"]))
          and all(k not in p or p["type"] in ("int", "float") and type(p[k]) in (int, float) for k in ("min", "max"))
          and not ("min" in p and "max" in p and p["min"] > p["max"]))
    if not ok:
        raise ComfyError("bad_param", "参数要写 node、input、type（int、float、str、bool），min、max 只用于数字")
    return p


def params_of(x) -> dict:
    if not isinstance(x, dict) or len(x) > MAX_PARAMS or not all(good_name(k) for k in x):
        raise ComfyError("bad_param", "params.json 要是 {参数名: 说明}")
    return {k: param_of(v) for k, v in x.items()}


def custom_of(x) -> list:
    """登记的自定义节点来源：仓库 + 40 位提交号。"""
    if not isinstance(x, list) or len(x) > 200:
        raise ComfyError("bad_custom_nodes", "custom_nodes 要是列表")
    for c in x:
        if (not isinstance(c, dict) or set(c) != {"repo", "commit", "classes"} or not isinstance(c["repo"], str) or not _REPO.fullmatch(c["repo"])
                or not isinstance(c["commit"], str) or not _COMMIT.fullmatch(c["commit"])
                or not isinstance(c["classes"], list) or not all(_text(n) for n in c["classes"])):
            raise ComfyError("bad_custom_nodes", "每项写 repo（https 仓库地址）、commit（40 位提交号）、classes（节点类型列表）")
    return x


# ------------------------------------------------------------------ 检查（CU-8-2）

def _strings(v):
    if isinstance(v, str):
        yield v
    for x in v.values() if isinstance(v, dict) else v if isinstance(v, list) else ():
        yield from _strings(x)


def _values(workflow):
    for k, n in workflow.items():
        for i, v in n["inputs"].items():
            if not is_link(v):
                for t in _strings(v):
                    yield k, i, t


def requires(workflow: dict, custom: list) -> dict:
    return {"nodes": sorted({n["class_type"] for n in workflow.values()}),
            "models": sorted({t for _, _, t in _values(workflow) if _MODEL.fullmatch(t)}), "custom_nodes": custom}


def _cycle(workflow):
    """有环时返回环上的一个节点。不用递归，免得长链撑爆栈。"""
    need = {k: {v[0] for v in n["inputs"].values() if is_link(v) and v[0] in workflow} for k, n in workflow.items()}
    users = {k: [] for k in need}
    for k, ds in need.items():
        for d in ds:
            users[d].append(k)
    left, todo = {k: len(ds) for k, ds in need.items()}, [k for k, ds in need.items() if not ds]
    while todo:
        for u in users[todo.pop()]:
            left[u] -= 1
            if not left[u]:
                todo.append(u)
    return next((k for k, n in left.items() if n > 0), None)


def fits(p: dict, v) -> bool:
    t = p["type"]
    if not (type(v) is int if t == "int" else type(v) in (int, float) if t == "float" else type(v) is {"str": str, "bool": bool}[t]):
        return False
    return not ("min" in p and v < p["min"] or "max" in p and v > p["max"])


def check(workflow: dict, params: dict, custom: list = ()) -> list:
    """返回 [{level, code, node?, input?, message}]；level 是 error、block 或 host。"""
    out = []

    def add(level, code, message, node=None, inp=None):
        out.append({"level": level, "code": code, "message": message, **({"node": node} if node else {}), **({"input": inp} if inp else {})})
    for k, n in workflow.items():
        for i, v in n["inputs"].items():
            if is_link(v) and (v[0] not in workflow or v[1] < 0):
                add("error", "dangling", f"连到不存在的节点 {v[0][:60]}", k, i)
    if (c := _cycle(workflow)) is not None:
        add("error", "cycle", "节点图里有环", c)
    for name, p in params.items():
        n = workflow.get(p["node"])
        if n is None or p["input"] not in n["inputs"] or is_link(n["inputs"][p["input"]]):
            add("error", "param_target", f"参数 {name} 指向的输入不存在或是连线", p["node"], p["input"])
        elif not fits(p, n["inputs"][p["input"]]):
            add("error", "param_value", f"参数 {name} 的现值不符合类型或范围", p["node"], p["input"])
    for k, i, t in _values(workflow):
        if _SECRET_KEY.search(i) and t.strip():
            add("block", "secret", "像是密钥，不能放进工作流", k, i)
        if "\n" not in t and (_ABS.match(t) or _UP.search(t)):
            add("block", "path", "绝对路径或 ..，只能写文件名或相对路径", k, i)
        if _MODEL.fullmatch(t) and not _SAFE_MODEL.fullmatch(t):
            add("host", "unsafe_model", "这种模型格式可能带可执行内容，优先换成 safetensors", k, i)
        if _URL.search(t):
            add("host", "url", "含网址，执行时可能去访问", k, i)
    known = CORE | {x for c in custom for x in c["classes"]}
    for k, n in workflow.items():
        if n["class_type"] not in known:
            add("host", "unlisted_node", f"{n['class_type']} 不在内置清单，也没在 requires.json 登记来源", k)
    return out


def having(findings, *levels) -> list:
    return [f for f in findings if f["level"] in levels]


# ------------------------------------------------------------------ diff 脚本（CU-3）

_OPS = {  # 操作：(必填字段, 可选字段)
    "add_node": ({"node", "class_type", "inputs"}, {"title"}), "remove_node": ({"node"}, set()),
    "replace_node": ({"node", "class_type", "inputs"}, {"title", "keep"}),
    "set_input": ({"node", "input", "value"}, {"was"}), "remove_input": ({"node", "input"}, {"was"}),
    "connect": ({"from", "to"}, {"was"}), "disconnect": ({"to"}, {"was"}), "set_title": ({"node", "title"}, set()),
    "set_param": ({"name", "node", "input", "type"}, {"min", "max", "label"}), "remove_param": ({"name"}, set()),
}


def apply(workflow: dict, params: dict, diff) -> tuple:
    """整份应用，返回新的 (节点图, 参数)；任何一条不对就抛 ComfyError，传入的对象不变。"""
    if not isinstance(diff, dict) or set(diff) - {"format", "base", "intent", "ops"} or diff.get("format") != FORMAT:
        raise ComfyError("bad_diff", f"diff 脚本只有 format（{FORMAT}）、base、intent、ops 四个字段")
    if not isinstance(diff.get("ops"), list) or len(diff["ops"]) > MAX_OPS or not isinstance(diff.get("intent", ""), str):
        raise ComfyError("bad_diff", f"ops 要是列表，最多 {MAX_OPS} 条；intent 是一句话")
    now = state_hash(workflow, params)
    if diff.get("base") != now:
        raise ComfyError("base_mismatch", "这份 diff 不是基于当前版本写的，没有改动。核对后把 base 换成 current", current=now)
    w, ps = copy.deepcopy(workflow), copy.deepcopy(params)
    for at, op in enumerate(diff["ops"], 1):
        try:
            _one(w, ps, op)
        except ComfyError as e:
            raise ComfyError(e.res["error"], f"第 {at} 条：{e.res.get('message', '')}；整份没有应用", at=at) from None
    w, ps = workflow_of(w), params_of(ps)
    if bad := having(check(w, ps), "error"):
        raise ComfyError("bad_result", "应用后的节点图不完整，整份没有应用", findings=bad)
    if len(canon(w).encode("utf-8")) > MAX_DOC:
        raise ComfyError("too_big", f"节点图超过 {MAX_DOC // 1024} KB")
    return w, ps


def _one(w, ps, op):
    kind = op.get("op") if isinstance(op, dict) else None
    if not isinstance(kind, str) or kind not in _OPS:
        raise ComfyError("bad_op", "不认识的操作，可用：" + "、".join(_OPS))
    must, may = _OPS[kind]
    keys = set(op) - {"op"}
    if not must <= keys <= must | may:
        raise ComfyError("bad_op", f"{kind} 要有 {'、'.join(sorted(must))}" + (f"，可选 {'、'.join(sorted(may))}" if may else ""))

    def node(k):
        if not isinstance(k, str) or k not in w:
            raise ComfyError("no_node", f"没有节点 {str(k)[:60]}")
        return w[k]

    def target(to):
        if not (isinstance(to, list) and len(to) == 2 and _text(to[1])):
            raise ComfyError("bad_op", "to 要写成 [节点, 输入名]")
        return node(to[0])["inputs"], to[1]

    def was(inputs, i):
        if "was" in op and (i not in inputs or not same(inputs[i], op["was"])):
            raise ComfyError("was_mismatch", f"输入 {i} 的现值和 was 不一样")

    def fresh():
        n = {"class_type": op["class_type"], "inputs": copy.deepcopy(op["inputs"])}
        if "title" in op:
            n["_meta"] = {"title": op["title"]}
            if not _text(op["title"]):
                raise ComfyError("bad_op", "title 不对")
        return workflow_of({op["node"]: n})[op["node"]]
    if kind in ("add_node", "replace_node") and not isinstance(op["node"], str):
        raise ComfyError("bad_op", "node 是字符串编号")
    if kind == "add_node":
        if op["node"] in w:
            raise ComfyError("node_exists", f"节点 {op['node']} 已经有了")
        w[op["node"]] = fresh()
    elif kind == "remove_node":
        node(op["node"])
        del w[op["node"]]
    elif kind == "replace_node":
        old, new = node(op["node"]), fresh()
        keep = op.get("keep", [i for i, v in old["inputs"].items() if is_link(v)])
        if not isinstance(keep, list) or not all(isinstance(i, str) and i in old["inputs"] for i in keep):
            raise ComfyError("bad_op", "keep 里有原节点没有的输入")
        new["inputs"] = {**{i: old["inputs"][i] for i in keep}, **new["inputs"]}
        w[op["node"]] = new
    elif kind == "set_title":
        if not _text(op["title"]):
            raise ComfyError("bad_op", "title 不对")
        node(op["node"])["_meta"] = {"title": op["title"]}
    elif kind in ("set_input", "remove_input"):
        inputs, i = target([op["node"], op["input"]])
        was(inputs, i)
        if kind == "set_input":
            if is_link(op["value"]):
                raise ComfyError("bad_op", "连线用 connect，不用 set_input")
            inputs[i] = copy.deepcopy(op["value"])
        elif i not in inputs:
            raise ComfyError("no_input", f"没有输入 {i}")
        else:
            del inputs[i]
    elif kind in ("connect", "disconnect"):
        inputs, i = target(op["to"])
        was(inputs, i)
        if kind == "connect":
            if not is_link(op["from"]) or op["from"][1] < 0:
                raise ComfyError("bad_op", "from 要写成 [节点, 输出序号]")
            node(op["from"][0])
            inputs[i] = list(op["from"])
        elif not is_link(inputs.get(i)):
            raise ComfyError("no_link", f"输入 {i} 没有连线")
        else:
            del inputs[i]
    elif kind == "set_param":
        if not good_name(op["name"]):
            raise ComfyError("bad_param", "参数名只用字母、数字、汉字、下划线和减号")
        ps[op["name"]] = param_of({k: v for k, v in op.items() if k not in ("op", "name")})
    elif not isinstance(op["name"], str) or op["name"] not in ps:
        raise ComfyError("no_param", "没有这个参数")
    else:
        del ps[op["name"]]


def make_diff(w1: dict, p1: dict, w2: dict, p2: dict, intent: str = "") -> dict:
    """从旧到新的 diff 脚本；apply(旧, 结果) 一定等于新。"""
    ops, links = [{"op": "remove_param", "name": k} for k in sorted(set(p1) - set(p2))], []
    title = lambda n: (n.get("_meta") or {}).get("title")

    def full(kind, k, n):
        return {"op": kind, "node": k, "class_type": n["class_type"], "inputs": n["inputs"], **({"title": title(n)} if title(n) else {})}
    ops += [{"op": "remove_node", "node": k} for k in sorted(set(w1) - set(w2))]
    for k in sorted(w2):
        n, o = w2[k], w1.get(k)
        if o is None:
            ops.append(full("add_node", k, n))
        elif o["class_type"] != n["class_type"] or title(o) and not title(n):
            ops.append({**full("replace_node", k, n), "keep": []})
        else:
            if title(n) != title(o):
                ops.append({"op": "set_title", "node": k, "title": title(n)})
            a, b = o["inputs"], n["inputs"]
            for i in sorted(set(a) | set(b)):
                if i in a and i in b and same(a[i], b[i]):
                    continue
                old = {"was": a[i]} if i in a else {}
                if i not in b:
                    ops.append({"op": "disconnect", "to": [k, i], **old} if is_link(a[i]) else {"op": "remove_input", "node": k, "input": i, **old})
                elif is_link(b[i]):
                    links.append({"op": "connect", "from": b[i], "to": [k, i], **old})   # 等新节点都加好再连
                else:
                    ops.append({"op": "set_input", "node": k, "input": i, "value": b[i], **old})
    ops += links + [{"op": "set_param", "name": k, **p2[k]} for k in sorted(p2) if k not in p1 or not same(p1[k], p2[k])]
    return {"format": FORMAT, "base": state_hash(w1, p1), "intent": intent, "ops": ops}


def changes(w1: dict, w2: dict) -> dict:
    """给展示用：哪些节点增、删、改。"""
    return {"added": sorted(set(w2) - set(w1)), "removed": sorted(set(w1) - set(w2)),
            "changed": sorted(k for k in set(w1) & set(w2) if not same(w1[k], w2[k]))}


# ------------------------------------------------------------------ 签名的包（CU-2、CU-8-1）

def seal(priv, name: str, workflow: dict, params: dict, custom: list, parent: str = "", intent: str = "") -> dict:
    """做成一个签名的版本：{manifest, files}。"""
    files = {"workflow.api.json": canon(workflow), "params.json": canon(params), "requires.json": canon(requires(workflow, custom))}
    m = {"format": FORMAT, "name": name, "intent": " ".join(intent.split())[:280], "parent": parent,
         "files": {k: sha(v) for k, v in files.items()}, "pk": O.pub_bytes(priv).hex()}
    doc = {"manifest": {**m, "sig": O.sign(priv, SIGN_TAG + canon(m).encode("utf-8")).hex()}, "files": files}
    if len(canon(doc).encode("utf-8")) > MAX_DOC:
        raise ComfyError("too_big", f"一个版本不能超过 {MAX_DOC // 1024} KB")
    return doc


def unseal(doc) -> dict:
    """核对结构、哈希、签名和内容，返回 {name, intent, parent, pk, hash, workflow, params, requires, findings}。
    只说明内容没被改过、是 pk 签的；这个 pk 可不可信由调用方判断。"""
    try:
        m, files = doc["manifest"], doc["files"]
        ok = (isinstance(m, dict) and set(m) == {"format", "name", "intent", "parent", "files", "pk", "sig"} and m["format"] == FORMAT
              and isinstance(files, dict) and set(doc) == {"manifest", "files"} and set(files) == set(FILES) == set(m["files"])
              and all(isinstance(v, str) for v in files.values()) and good_name(m["name"])
              and isinstance(m["intent"], str) and len(m["intent"]) <= 280 and (m["parent"] == "" or HASH.fullmatch(m["parent"]))
              and HASH.fullmatch(m["pk"]) and re.fullmatch(r"[0-9a-f]{128}", m["sig"])
              and len(canon(doc).encode("utf-8")) <= MAX_DOC)
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        ok = False
    if not ok:
        raise ComfyError("bad_package", "包的格式不对")
    if any(sha(files[k]) != m["files"][k] for k in FILES):
        raise ComfyError("bad_hash", "包里的文件和清单对不上，可能被改过")
    if not O.verify(bytes.fromhex(m["pk"]), bytes.fromhex(m["sig"]), SIGN_TAG + canon({k: v for k, v in m.items() if k != "sig"}).encode("utf-8")):
        raise ComfyError("bad_signature", "签名不对，可能被改过")
    raw = {k: loads(files[k]) for k in FILES}
    w, ps, r = workflow_of(raw["workflow.api.json"]), params_of(raw["params.json"]), raw["requires.json"]
    if not isinstance(r, dict) or not same(w, raw["workflow.api.json"]) or not same(r, requires(w, custom_of(r.get("custom_nodes")))):
        raise ComfyError("bad_package", "依赖清单和节点图对不上")
    f = check(w, ps, r["custom_nodes"])
    if bad := having(f, "error"):
        raise ComfyError("bad_package", "节点图不完整", findings=bad)
    return {"name": m["name"], "intent": m["intent"], "parent": m["parent"], "pk": m["pk"], "hash": state_hash(w, ps),
            "workflow": w, "params": ps, "requires": r, "findings": f}


def pack(doc: dict) -> bytes:
    """.cwf：内容相同，打出来的字节就相同。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in [(MANIFEST, canon(doc["manifest"]))] + [(k, doc["files"][k]) for k in FILES]:
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, text.encode("utf-8"))
    return buf.getvalue()


def unpack(data: bytes) -> dict:
    """只在内存里读固定的四个文件，不解压到磁盘。"""
    try:
        if len(data) > 2 * MAX_DOC:
            raise ValueError
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sorted(i.filename for i in z.infolist()) != sorted((MANIFEST, *FILES)):
                raise ValueError
            texts = {}
            for i in z.infolist():
                with z.open(i) as f:
                    b = f.read(MAX_DOC + 1)       # 不信压缩包自报的大小
                if len(b) > MAX_DOC:
                    raise ValueError
                texts[i.filename] = b.decode("utf-8")
    except Exception:                             # 坏的 zip 会抛各种异常
        raise ComfyError("bad_package", "不是合格的 .cwf，或里面多了少了文件") from None
    return {"manifest": loads(texts.pop(MANIFEST)), "files": texts}
