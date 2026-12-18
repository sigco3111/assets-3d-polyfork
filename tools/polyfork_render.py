import json, struct, io
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NC = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def parse_glb(data):
    magic, ver, length = struct.unpack('<4sII', data[:12])
    assert magic == b'glTF'
    off = 12
    js = None
    binc = b''
    while off + 8 <= len(data):
        cl, ct = struct.unpack('<II', data[off:off + 8])
        chunk = data[off + 8:off + 8 + cl]
        off += 8 + cl
        if ct == 0x4E4F534A:
            js = json.loads(bytes(chunk).decode('utf-8'))
        elif ct == 0x004E4942 and not binc:
            binc = bytes(chunk)
    assert js is not None
    return js, binc


def read_acc(js, binc, idx):
    a = js['accessors'][idx]
    dt = np.dtype(CT[a['componentType']])
    n = NC[a['type']]
    cnt = a['count']
    if 'bufferView' not in a:
        return np.zeros((cnt, n), dtype=np.float64)
    bv = js['bufferViews'][a['bufferView']]
    base = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    stride = bv.get('byteStride') or dt.itemsize * n
    raw = np.frombuffer(binc, dtype=np.uint8)
    ix = base + np.arange(cnt)[:, None] * stride + np.arange(dt.itemsize * n)[None, :]
    arr = np.ascontiguousarray(raw[ix]).view(dt).reshape(cnt, n).astype(np.float64)
    if a.get('normalized'):
        if dt.kind == 'u':
            arr = arr / float(np.iinfo(dt).max)
        elif dt.kind == 'i':
            arr = np.maximum(arr / float(np.iinfo(dt).max), -1.0)
    return arr


def node_matrix(nd):
    if 'matrix' in nd:
        return np.array(nd['matrix'], dtype=float).reshape(4, 4).T
    t = nd.get('translation', [0, 0, 0])
    x, y, z, w = nd.get('rotation', [0, 0, 0, 1])
    s = np.array(nd.get('scale', [1, 1, 1]), dtype=float)
    R = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3] = R * s[None, :]
    M[:3, 3] = t
    return M


def collect(js, binc):
    tris = []
    cols = []

    def visit(i, M, depth=0):
        if depth > 64:
            return
        nd = js['nodes'][i]
        M2 = M @ node_matrix(nd)
        if 'mesh' in nd:
            for pr in js['meshes'][nd['mesh']]['primitives']:
                if pr.get('mode', 4) != 4:
                    continue
                at = pr['attributes']
                P = read_acc(js, binc, at['POSITION'])[:, :3]
                P = (np.concatenate([P, np.ones((len(P), 1))], axis=1) @ M2.T)[:, :3]
                if 'indices' in pr:
                    I = read_acc(js, binc, pr['indices'])[:, 0].astype(np.int64)
                else:
                    I = np.arange(len(P), dtype=np.int64)
                I = I[:len(I) // 3 * 3].reshape(-1, 3)
                if len(I) == 0:
                    continue
                if 'COLOR_0' in at:
                    C = read_acc(js, binc, at['COLOR_0'])[:, :3]
                    if C.max() > 1.0:
                        C = C / (255.0 if C.max() <= 255.0 else 65535.0)
                else:
                    bc = [0.7, 0.7, 0.7]
                    try:
                        m = js['materials'][pr['material']]['pbrMetallicRoughness']
                        bc = m.get('baseColorFactor', [0.7, 0.7, 0.7, 1])[:3]
                    except Exception:
                        pass
                    C = np.tile(np.array(bc, dtype=float), (len(P), 1))
                C = np.power(np.clip(C, 0, 1), 1 / 2.2)
                tris.append(P[I])
                cols.append(C[I].mean(axis=1))
        for c in nd.get('children', []):
            visit(c, M2, depth + 1)

    nodes = js.get('nodes', [])
    if js.get('scenes'):
        roots = js['scenes'][js.get('scene', 0)].get('nodes', [])
    else:
        ch = set(c for nd in nodes for c in nd.get('children', []))
        roots = [i for i in range(len(nodes)) if i not in ch]
    for r in roots:
        visit(r, np.eye(4))
    assert tris, 'no triangles'
    return np.concatenate(tris, axis=0), np.concatenate(cols, axis=0)


def render(glb_bytes, out_png):
    js, binc = parse_glb(glb_bytes)
    T, C = collect(js, binc)
    # glTF Y-up -> plot (x, -z, y)
    T = np.stack([T[..., 0], -T[..., 2], T[..., 1]], axis=-1)
    flat = T.reshape(-1, 3)
    ctr = (flat.max(0) + flat.min(0)) / 2.0
    ext = max((flat.max(0) - flat.min(0)).max(), 1e-6)
    T = (T - ctr) / ext
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.linalg.norm(n, axis=1)
    ln[ln < 1e-12] = 1.0
    n = n / ln[:, None]
    L = np.array([0.4, -0.5, 0.8])
    L = L / np.linalg.norm(L)
    shade = 0.5 + 0.5 * np.clip(np.abs(n @ L), 0, 1)
    cols = np.clip(C * shade[:, None], 0, 1)
    fig = plt.figure(figsize=(6, 6), dpi=100)
    ax = fig.add_subplot(111, projection='3d')
    ax.add_collection3d(Poly3DCollection(T, facecolors=cols, edgecolors='none'))
    ax.set_xlim(-0.6, 0.6)
    ax.set_ylim(-0.6, 0.6)
    ax.set_zlim(-0.6, 0.6)
    try:
        ax.set_box_aspect((1, 1, 1), zoom=1.5)
    except Exception:
        ax.set_box_aspect((1, 1, 1))
    ax.view_init(elev=28, azim=-55)
    ax.set_axis_off()
    fig.savefig(out_png, dpi=100, facecolor='white')
    plt.close(fig)
