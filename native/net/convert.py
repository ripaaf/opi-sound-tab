"""Turns an ONNX model with fixed sizes into the small program that native/net.c runs. Only needed to make the .net files again.

python native/net/convert.py <model.onnx> <out.net> [--f16] [NAME=SIZE ...]   sizes for inputs that the model leaves open
"""
import struct
from pathlib import Path

import numpy as np
def vi(b,i):
    r=s=0
    while True:
        c=b[i]; i+=1; r|=(c&127)<<s; s+=7
        if c<128: return r,i
def fields(b):
    i=0
    while i<len(b):
        k,i=vi(b,i); w=k&7; f=k>>3
        if w==0: v,i=vi(b,i)
        elif w==2: n,i=vi(b,i); v=b[i:i+n]; i+=n
        elif w==5: v=b[i:i+4]; i+=4
        elif w==1: v=b[i:i+8]; i+=8
        yield f,w,v
sg=lambda v: v-(1<<64) if v>>63 else v
def ints(w,v):
    if w==0: return [sg(v)]
    o=[];i=0
    while i<len(v): x,i=vi(v,i); o.append(sg(x))
    return o
DT={1:'f4',2:'u1',3:'i1',6:'i4',7:'i8',9:'?',10:'f2',11:'f8'}
def tensor(b):
    d=[];t=1;raw=None;name='';fl=[];il=[]
    for f,w,v in fields(b):
        if f==1: d+=ints(w,v)
        elif f==2: t=v
        elif f==8: name=v.decode()
        elif f==9: raw=v
        elif f==4: fl.append(np.frombuffer(v,'f4'))
        elif f in(5,7): il+=ints(w,v)
    a=np.frombuffer(raw,DT[t]) if raw is not None else np.concatenate(fl) if fl else np.array(il,DT[t]); return name,a.reshape(d)
def attr(b):
    n='';r={}
    for f,w,v in fields(b):
        if f==1:n=v.decode()
        elif f==2:r['f']=struct.unpack('f',v)[0]
        elif f==3:r['i']=sg(v)
        elif f==4:r['s']=v.decode('latin1')
        elif f==5:r['t']=tensor(v)[1]
        elif f==6:r['g']=graph(v)
        elif f==7:r.setdefault('fs',[]).append(np.frombuffer(v,'f4'))
        elif f==8:r.setdefault('is',[]).extend(ints(w,v))
    v=next((r[k] for k in ('t','g','is','s','f','i') if k in r),None); 
    if 'fs' in r: v=np.concatenate(r['fs'])
    return n,v
class N: pass
def node(b):
    n=N(); n.i=[];n.o=[];n.a={};n.op='';n.name=''
    for f,w,v in fields(b):
        if f==1:n.i.append(v.decode())
        elif f==2:n.o.append(v.decode())
        elif f==3:n.name=v.decode()
        elif f==4:n.op=v.decode()
        elif f==5:k,x=attr(v);n.a[k]=x
    return n
def vinfo(b):
    name='';d=[]
    for f,w,v in fields(b):
        if f==1:name=v.decode()
        elif f==2:
            for f2,_,v2 in fields(v):
                if f2==1:
                    for f3,_,v3 in fields(v2):
                        if f3==2:
                            for f4,_,v4 in fields(v3):
                                x=None
                                for f5,w5,v5 in fields(v4): x=sg(v5) if f5==1 else v5.decode()
                                d.append(x)
    return name,d
def graph(b):
    g=N(); g.n=[];g.w={};g.i=[];g.o=[]
    for f,w,v in fields(b):
        if f==1:g.n.append(node(v))
        elif f==5:k,a=tensor(v);g.w[k]=a
        elif f==11:g.i.append(vinfo(v))
        elif f==12:g.o.append(vinfo(v))
    return g
def load(p):
    for f,w,v in fields(open(p,'rb').read()):
        if f==7: return graph(v)


# ------------------------------------------------------------------ run the graph once with numpy: this finds every size and folds what is constant
def sigmoid(x):
    return 1 / (1 + np.exp(-x))


def slices(shape, st, en, ax, sp):
    s = [slice(None)] * len(shape)
    for a, b, k, d in zip(st, en, ax, sp):
        s[k] = slice(int(a), int(b) if d > 0 or b > -(1 << 40) else None, int(d))
    return tuple(s)


def spread(w, d):
    """A dilated filter as a normal one with zeros in it."""
    if d == 1:
        return w
    y = np.zeros(w.shape[:-1] + ((w.shape[-1] - 1) * d + 1,), w.dtype)
    y[..., ::d] = w
    return y


def conv(x, w, b, a):
    sh, sw = a.get('strides', [1, 1])
    p = a.get('pads', [0] * 4)
    g = a.get('group', 1)
    x = np.pad(x, ((0, 0), (0, 0), (p[0], p[2]), (p[1], p[3])))
    n, c, H, W = x.shape
    o, ic, kh, kw = w.shape
    oh, ow = (H - kh) // sh + 1, (W - kw) // sw + 1
    y = np.zeros((n, o, oh, ow), np.float32)
    for q in range(o):
        gi = q // (o // g)
        for i in range(kh):
            for j in range(kw):
                y[:, q] += np.tensordot(x[:, gi * ic:(gi + 1) * ic, i:i + oh * sh:sh, j:j + ow * sw:sw], w[q, :, i, j], ([1], [0]))
    return y if b is None else y + b[None, :, None, None]


def gru(x, W, R, B, h, a):
    T, n, _ = x.shape
    H = a['hidden_size']
    Y = np.zeros((T, W.shape[0], n, H), np.float32)
    hn = []
    for d in range(W.shape[0]):
        s = np.zeros((n, H), np.float32) if h is None else h[d]
        wb, rb = B[d][:3 * H], B[d][3 * H:]
        for t in range(T)[::-1] if d else range(T):
            wx, rh = x[t] @ W[d].T + wb, s @ R[d].T + rb
            z, r = sigmoid(wx[:, :H] + rh[:, :H]), sigmoid(wx[:, H:2 * H] + rh[:, H:2 * H])
            s = (1 - z) * np.tanh(wx[:, 2 * H:] + r * rh[:, 2 * H:]) + z * s
            Y[t, d] = s
        hn.append(s)
    return Y, np.stack(hn)


def lstm(x, W, R, B, h, c, a):
    T, n, _ = x.shape
    H = a['hidden_size']
    Y = np.zeros((T, W.shape[0], n, H), np.float32)
    hn, cn = [], []
    for d in range(W.shape[0]):
        s, k = (np.zeros((n, H), np.float32) if q is None else q[d] for q in (h, c))
        for t in range(T)[::-1] if d else range(T):
            z = x[t] @ W[d].T + s @ R[d].T + B[d][:4 * H] + B[d][4 * H:]
            i, o, f, g = (z[:, j * H:(j + 1) * H] for j in range(4))
            k = sigmoid(f) * k + sigmoid(i) * np.tanh(g)
            s = sigmoid(o) * np.tanh(k)
            Y[t, d] = s
        hn.append(s)
        cn.append(k)
    return Y, np.stack(hn), np.stack(cn)


def erf(x):
    from math import erf as e
    return np.vectorize(e, otypes=[np.float32])(x)


def do(n, v):
    """The outputs of one node."""
    a, op = n.a, n.op
    x = v[0] if v else None
    if op in ('Add', 'Sub', 'Mul', 'Div', 'Pow', 'Mod'):
        r = {'Add': np.add, 'Sub': np.subtract, 'Mul': np.multiply, 'Pow': np.power, 'Mod': np.mod, 'Div': lambda p, q: p // q if p.dtype.kind == 'i' else p / q}[op](x, v[1])
        return [r.astype(x.dtype)]
    one = {'Relu': lambda q: np.maximum(q, 0), 'Sigmoid': sigmoid, 'Tanh': np.tanh, 'Sqrt': np.sqrt, 'Log': np.log, 'Erf': erf, 'Identity': lambda q: q}
    if op in one:
        return [one[op](x)]
    if op == 'Constant':
        return [np.asarray(a['value'])]
    if op == 'Shape':
        return [np.array(x.shape, np.int64)]
    if op == 'ConstantOfShape':
        return [np.full(x.astype(int), np.asarray(a.get('value', np.zeros(1, np.float32))).reshape(-1)[0])]
    if op == 'Cast':
        return [x.astype(DT[a['to']]) if a['to'] != 1 or x.dtype.kind != 'f' else x.astype(np.float32)]
    if op == 'Reshape':
        s = [x.shape[i] if d == 0 else int(d) for i, d in enumerate(v[1])]
        return [x.reshape(s)]
    if op == 'Flatten':
        k = a.get('axis', 1)
        return [x.reshape(int(np.prod(x.shape[:k])), -1)]
    if op == 'Transpose':
        return [x.transpose(a.get('perm', range(x.ndim)[::-1]))]
    if op in ('Unsqueeze', 'Squeeze'):
        ax = a.get('axes') if 'axes' in a else v[1].tolist() if len(v) > 1 else None
        if op == 'Squeeze':
            return [x.squeeze(tuple(ax) if ax is not None else None)]
        k = x.ndim + len(ax)
        for i in sorted(i % k for i in ax):
            x = np.expand_dims(x, i)
        return [x]
    if op == 'Slice':
        st, en = v[1], v[2]
        ax = v[3] if len(v) > 3 and v[3] is not None else range(len(st))
        return [x[slices(x.shape, st, en, ax, v[4] if len(v) > 4 else [1] * len(st))]]
    if op == 'Split':
        ax = a.get('axis', 0)
        s = v[1] if len(v) > 1 else a.get('split') or [x.shape[ax] // len(n.o)] * len(n.o)
        return np.split(x, np.cumsum(s)[:-1], ax)
    if op == 'Concat':
        return [np.concatenate(v, a['axis'])]
    if op == 'Gather':
        return [np.take(x, v[1], a.get('axis', 0))]
    if op == 'Pad':
        p = np.array(v[1]).reshape(2, -1).T
        return [np.pad(x, p, constant_values=0 if len(v) < 3 or v[2] is None else float(v[2]))]
    if op == 'Conv' and x.ndim == 3:  # one dimension: a picture of height 1
        b = {'strides': [1, a.get('strides', [1])[0]], 'pads': [0, a.get('pads', [0, 0])[0], 0, a.get('pads', [0, 0])[1]], 'group': a.get('group', 1), 'dil': a.get('dilations', [1])[0]}
        return [conv(x[:, :, None], spread(v[1], b['dil'])[:, :, None], v[2] if len(v) > 2 else None, b)[:, :, 0]]
    if op == 'Conv':
        return [conv(x, v[1], v[2] if len(v) > 2 else None, a)]
    if op == 'Gemm':
        p, q = (x.T if a.get('transA') else x), (v[1].T if a.get('transB') else v[1])
        assert a.get('alpha', 1) == 1 and a.get('beta', 1) == 1
        return [(p @ q + (v[2] if len(v) > 2 else 0)).astype(np.float32)]
    if op == 'MatMul':
        return [np.matmul(x, v[1])]
    if op == 'LayerNormalization':
        assert a.get('axis', -1) in (-1, x.ndim - 1)
        d = x - x.mean(-1, keepdims=True)
        return [d / np.sqrt((d * d).mean(-1, keepdims=True) + a.get('epsilon', 1e-5)) * v[1] + (v[2] if len(v) > 2 else 0)]
    if op in ('ReduceSum', 'ReduceMean'):
        ax = a.get('axes') if 'axes' in a else v[1].tolist() if len(v) > 1 and v[1] is not None else None
        return [(np.sum if op == 'ReduceSum' else np.mean)(x, axis=None if ax is None else tuple(ax), keepdims=bool(a.get('keepdims', 1)))]
    if op == 'Softmax':
        ax = a.get('axis', -1)
        e = np.exp(x - x.max(ax, keepdims=True))
        return [e / e.sum(ax, keepdims=True)]
    if op == 'Clip':
        return [np.clip(x, -np.inf if len(v) < 2 or v[1] is None else v[1], np.inf if len(v) < 3 or v[2] is None else v[2]).astype(x.dtype)]
    if op == 'BatchNormalization':
        s, b, m, r = (q.reshape((1, -1) + (1,) * (x.ndim - 2)) for q in v[1:5])
        return [(x - m) / np.sqrt(r + a.get('epsilon', 1e-5)) * s + b]
    # an 8-bit model is run in full precision, with its 8-bit weights: the input keeps its value and gets the scale 1
    if op == 'DynamicQuantizeLinear':
        return [x, np.float32(1), np.float32(0)]
    if op == 'MatMulInteger':
        return [np.matmul(x, v[1].astype(np.float32) - (v[3].astype(np.float32) if len(v) > 3 else 0))]
    raise NotImplementedError(op)


NAMES = {'GRU', 'LSTM', 'DynamicQuantizeLSTM'}


def simplify(g):
    """8-bit LSTMs become normal ones."""
    for n in g.n:
        if n.op == 'DynamicQuantizeLSTM':
            for k, s, z in ((1, 8, 9), (2, 10, 11)):
                w, sc, zp = g.w[n.i[k]].astype(np.float32), g.w[n.i[s]], g.w[n.i[z]]
                sh = (-1,) + (1,) * (w.ndim - 1) if np.size(sc) == w.shape[0] else (1, 1, -1) if np.size(sc) == w.shape[2] else ()
                w = (w - np.asarray(zp, np.float32).reshape(sh)) * np.asarray(sc).reshape(sh)
                g.w[n.i[k] + '.f'] = np.ascontiguousarray(w.transpose(0, 2, 1))  # stored the other way round
                n.i[k] += '.f'
            n.op, n.i = 'LSTM', n.i[:8]


def trace(g, feed):
    """name -> value, and the names that do not depend on the input."""
    val, const = dict(g.w), set(g.w)
    val.update(feed)
    for n in g.n:
        v = [val[i] if i else None for i in n.i]
        while v and v[-1] is None:
            v.pop()
        v += [None] * (8 - len(v)) if n.op in NAMES else []
        if n.op == 'GRU':
            assert n.a.get('linear_before_reset') == 1
            r = gru(v[0], v[1], v[2], v[3], v[5], n.a)
        elif n.op == 'LSTM':
            r = lstm(v[0], v[1], v[2], v[3], v[5], v[6], n.a)
        else:
            r = do(n, v)
        for o, y in zip(n.o, r):
            val[o] = y
            if n.op == 'Shape' or all(i in const for i in n.i if i) or n.op == 'DynamicQuantizeLinear' and o != n.o[0]:
                const.add(o)
    return val, const


# ------------------------------------------------------------------ write it down as steps for the C side
OPS = {k: i for i, k in enumerate('END COPY ADD SUB MUL DIV POW ACC FILL RELU SIGMOID TANH SQRT LOG ERF SQR EXP CLIP DENSE DEPTH GRU LSTM DOT MIX NORM SOFTMAX TAKE'.split())}
ELEM = {'Relu': 'RELU', 'Sigmoid': 'SIGMOID', 'Tanh': 'TANH', 'Sqrt': 'SQRT', 'Log': 'LOG', 'Erf': 'ERF'}


class View:
    """Part of a buffer, in any order: slicing, turning and reshaping cost nothing."""

    def __init__(self, buf, shape, stride=None, off=0):
        self.buf, self.shape, self.off = buf, tuple(int(d) for d in shape), int(off)
        self.stride = tuple(stride) if stride is not None else natural(self.shape)

    def full(self):
        return [(d, s) for d, s in zip(self.shape, self.stride) if d != 1]

    def dense(self):  # its numbers fill one piece of memory, in some order
        want = 1
        for s, d in sorted((s, d) for d, s in self.full()):
            if s != want:
                return False
            want *= d
        return True

    def plain(self):
        want = 1
        for d, s in self.full()[::-1]:
            if s != want:
                return False
            want *= d
        return True


def natural(shape):
    s, r = 1, []
    for d in shape[::-1]:
        r.append(s)
        s *= d
    return tuple(r[::-1])


class Writer:
    def __init__(self):
        self.steps, self.size, self.weights, self.known, self.keep = [], [], [], {}, set()
        self.w = self.buffer(0)  # buffer 0: small constants
        self.p = self.buffer(0)  # buffer 1: matrices. The C side repacks them and then gives this memory back
        self.nw, self.np, self.mats = 0, 0, []

    def buffer(self, n):
        self.size.append(int(n))
        return len(self.size) - 1

    def new(self, shape):
        return View(self.buffer(np.prod(shape, dtype=np.int64)), shape)

    def const(self, a, whole=False):
        a = np.ascontiguousarray(a, np.float32)
        k = (a.tobytes(), a.shape)
        if k not in self.known:
            self.known[k] = View(self.w, a.shape, None, self.nw)
            self.weights.append(a.reshape(-1))
            self.nw += a.size
        return self.known[k]

    def matrix(self, a):
        a = np.ascontiguousarray(a, np.float32)
        k = ('m', a.tobytes(), a.shape)
        if k not in self.known:
            self.known[k] = View(self.p, a.shape, None, self.np)
            self.mats.append(a.reshape(-1))
            self.np += a.size
        return self.known[k]

    def step(self, op, reads, writes, *args):
        self.steps.append((OPS[op], reads, writes, args))

    def nd(self, op, dst, *src):
        """dst = src0 op src1 over any strides. Neighbouring axes that lie next to each other in every buffer are joined."""
        shape = dst.shape
        st = [dst.stride] + [spread_to(s, shape) for s in src]
        ax = sorted((i for i, d in enumerate(shape) if d != 1), key=lambda i: tuple(-abs(s[i]) for s in st))
        dims = []
        for i in ax:
            row = [shape[i]] + [s[i] for s in st]
            if dims and all(p == q * row[0] for p, q in zip(dims[-1][1:], row[1:])):
                dims[-1] = [dims[-1][0] * row[0]] + row[1:]
            else:
                dims.append(row)
        dims = dims or [[1] + [0] * len(st)]
        assert len(dims) <= 6, dims
        self.step(op, list(src), [dst], len(dims), *[x for d in dims for x in d + [0] * (4 - len(d))])
        return dst

    def plain(self, v):
        return v if v.plain() else self.nd('COPY', self.new(v.shape), v)

    def like(self, v):
        """An empty buffer with its axes in the same order as v."""
        order = sorted(range(len(v.shape)), key=lambda i: (-v.stride[i], i))
        st, n = [0] * len(v.shape), 1
        for i in order[::-1]:
            st[i] = n
            n *= v.shape[i]
        return View(self.buffer(n), v.shape, st)

    def elem(self, op, v, *more):
        if not v.dense():
            v = self.nd('COPY', self.like(v), v)
        o = View(self.buffer(np.prod(v.shape, dtype=np.int64)), v.shape, v.stride)
        self.step(op, [v], [o], int(np.prod(v.shape, dtype=np.int64)), *more)
        return o

    def dense(self, x, w, b):
        """rows x (in) -> rows x (out). w: (in, out). The rows of x may overlap or have gaps."""
        rows, i = int(np.prod(x.shape[:-1], dtype=np.int64)), x.shape[-1]
        lead = [q for q in x.full() if q != (i, 1)] if x.stride[-1] == 1 or i == 1 else None
        if lead is None or len(lead) > 1 and any(p[1] != q[0] * q[1] for p, q in zip(lead, lead[1:])) or i == 1:
            x = self.plain(x)
            lead = []
        sx = lead[-1][1] if lead else i
        o = self.new(x.shape[:-1] + (w.shape[1],))
        self.step('DENSE', [x, self.matrix(w), self.const(b if b is not None else np.zeros(w.shape[1]))], [o], rows, i, w.shape[1], sx)
        return o


def spread_to(v, shape):
    k = len(shape) - len(v.shape)
    return tuple(0 for _ in range(k)) + tuple(0 if d == 1 else s for d, s in zip(v.shape, v.stride))


def fbits(x):
    return struct.unpack('<i', struct.pack('<f', float(x)))[0]


def lower(g, val, const, rings=()):
    """rings: inputs that are only joined with new rows. The host keeps them inside the joined buffer, so nothing is copied."""
    W, V = Writer(), {}
    users = {}
    for n in g.n:
        for i in n.i:
            users.setdefault(i, []).append(n)
    for name, _ in g.i:
        if name in g.w:
            continue
        a = val[name]
        if name in rings:
            c, = users[name]
            ax = c.a['axis'] % a.ndim
            assert c.op == 'Concat' and c.i[0] == name
            whole = W.new(val[c.o[0]].shape)
            V[name] = View(whole.buf, a.shape, whole.stride)
            V['ring:' + c.o[0]] = whole
        else:
            V[name] = W.new(a.shape)
        W.keep.add(V[name].buf)

    def get(i):
        if i not in V:
            assert i in const, i
            return W.const(val[i])
        return V[i]

    for n in g.n:
        if all(o in const for o in n.o):
            continue
        a, op, out = n.a, n.op, val[n.o[0]]
        v0 = get(n.i[0]) if op != 'Concat' else None
        r = None
        if op in ('Add', 'Sub', 'Mul', 'Div', 'Pow'):
            if op == 'Pow' and n.i[1] in const and val[n.i[1]].size == 1 and float(val[n.i[1]].reshape(-1)[0]) in (2, .5):
                r = W.elem('SQR' if val[n.i[1]].reshape(-1)[0] == 2 else 'SQRT', v0)
            else:
                v1 = get(n.i[1])
                big = v0 if np.prod(v0.shape) >= np.prod(v1.shape) and len(v0.shape) == out.ndim and v0.shape == out.shape else v1 if v1.shape == out.shape else None
                r = W.nd(op.upper(), W.like(big) if big else W.new(out.shape), v0, v1)
        elif op in ELEM:
            r = W.elem(ELEM[op], v0)
        elif op == 'Clip':
            lo, hi = (float(val[n.i[k]]) if len(n.i) > k and n.i[k] else d for k, d in ((1, -3e38), (2, 3e38)))
            r = W.elem('CLIP', v0, fbits(lo), fbits(hi))
        elif op in ('Cast', 'Identity', 'DynamicQuantizeLinear'):
            r = v0
        elif op in ('Reshape', 'Flatten', 'Squeeze', 'Unsqueeze'):
            r = reshape(W, v0, out.shape)
        elif op == 'Transpose':
            p = a.get('perm', list(range(len(v0.shape)))[::-1])
            r = View(v0.buf, [v0.shape[i] for i in p], [v0.stride[i] for i in p], v0.off)
        elif op == 'Slice':
            st = [val[i] if i else None for i in n.i[1:]]
            ax = st[2] if len(st) > 2 and st[2] is not None else range(len(st[0]))
            sl = slices(v0.shape, st[0], st[1], ax, st[3] if len(st) > 3 else [1] * len(st[0]))
            off, stride = v0.off, list(v0.stride)
            for i, q in enumerate(sl):
                b, _, k = q.indices(v0.shape[i])
                off += b * stride[i]
                stride[i] *= k
            r = View(v0.buf, out.shape, stride, off)
        elif op == 'Split':
            ax, off = a.get('axis', 0) % len(v0.shape), v0.off
            for o in n.o:
                V[o] = View(v0.buf, val[o].shape, v0.stride, off)
                off += val[o].shape[ax] * v0.stride[ax]
            continue
        elif op == 'Concat':
            ax, ring = a['axis'] % out.ndim, V.get('ring:' + n.o[0])
            parts = [get(i) for i in n.i]
            r = ring or W.new(out.shape)
            off = 0
            for q, p in enumerate(parts):
                if not (ring and q == 0) and p.shape[ax]:
                    W.nd('COPY', View(r.buf, p.shape, r.stride, r.off + off * r.stride[ax]), p)
                off += p.shape[ax]
        elif op == 'Gather':
            ax, ix = a.get('axis', 0) % len(v0.shape), val[n.i[1]]
            i = ix.reshape(-1).astype(int)
            i = np.where(i < 0, i + v0.shape[ax], i)
            step = int(i[1] - i[0]) if len(i) > 1 else 1
            if len(i) == 1 or (np.diff(i) == step).all():
                sh, st = list(v0.shape), list(v0.stride)
                sh[ax:ax + 1], st[ax:ax + 1] = ([], []) if ix.ndim == 0 else ([len(i)], [st[ax] * step])
                r = View(v0.buf, sh, st, v0.off + int(i[0]) * v0.stride[ax])
            else:
                r = W.new(out.shape)
                if out.size == len(i):  # single numbers from all over the place
                    W.step('TAKE', [View(v0.buf, (1,), (1,), v0.off)], [r], len(i), *(i * v0.stride[ax]).tolist())
                for k, j in enumerate(i if out.size > len(i) else []):
                    sh = list(v0.shape)
                    sh[ax] = 1
                    W.nd('COPY', View(r.buf, sh, r.stride[:ax] + (0,) + r.stride[ax + ix.ndim:], r.off + k * r.stride[ax + ix.ndim - 1]), View(v0.buf, sh, v0.stride, v0.off + int(j) * v0.stride[ax]))
        elif op == 'Pad':
            p = np.array(val[n.i[1]]).reshape(2, -1)
            r = padded(W, v0, p[0], p[1])
        elif op == 'Conv':
            r = lower_conv(W, v0, val[n.i[1]], val[n.i[2]] if len(n.i) > 2 and n.i[2] else None, a)
        elif op == 'Gemm':
            w = val[n.i[1]]
            assert not a.get('transA') and n.i[1] in const
            r = W.dense(v0, w.T if a.get('transB') else w, np.broadcast_to(val[n.i[2]], (out.shape[-1],)) if len(n.i) > 2 else None)
        elif op in ('MatMul', 'MatMulInteger'):
            if n.i[1] in const:
                w = val[n.i[1]].astype(np.float32) - (val[n.i[3]].astype(np.float32) if op == 'MatMulInteger' and len(n.i) > 3 else 0)
                if w.ndim == 2:
                    r = W.dense(v0, w, None)
                else:  # one matrix for each group
                    x = W.plain(v0)
                    G = int(np.prod(w.shape[:-2]))
                    lead = x.shape[:-2]
                    assert lead[len(lead) - (w.ndim - 2):] == w.shape[:-2], (x.shape, w.shape)
                    many, M = int(np.prod(lead)) // G, x.shape[-2]
                    w = w.reshape(G, *w.shape[-2:])
                    r = W.new(out.shape)
                    for k in range(many):
                        for q in range(G):
                            i = k * G + q
                            W.step('DENSE', [View(x.buf, (M, x.shape[-1]), None, x.off + i * M * x.shape[-1]), W.matrix(w[q]), W.const(np.zeros(w.shape[2]))],
                                   [View(r.buf, (M, w.shape[2]), None, r.off + i * M * w.shape[2])], M, w.shape[1], w.shape[2], w.shape[1])
            else:
                r = lower_product(W, v0, get(n.i[1]), out.shape)
        elif op == 'LayerNormalization':
            x = W.plain(v0)
            r = W.new(out.shape)
            k = x.shape[-1]
            W.step('NORM', [x, W.const(val[n.i[1]]), W.const(val[n.i[2]] if len(n.i) > 2 else np.zeros(k))], [r], int(np.prod(x.shape)) // k, k, fbits(a.get('epsilon', 1e-5)))
        elif op == 'BatchNormalization':
            s, b, m, q = (val[i] for i in n.i[1:5])
            k = (s / np.sqrt(q + a.get('epsilon', 1e-5))).astype(np.float32)
            sh = (1, -1) + (1,) * (out.ndim - 2)
            r = W.nd('ADD', W.like(v0), W.nd('MUL', W.like(v0), v0, W.const(k.reshape(sh))), W.const((b - m * k).reshape(sh)))
        elif op in ('ReduceSum', 'ReduceMean'):
            ax = a.get('axes') if 'axes' in a else val[n.i[1]].tolist() if len(n.i) > 1 and n.i[1] else list(range(len(v0.shape)))
            ax = {i % len(v0.shape) for i in ax}
            sh = [1 if i in ax else d for i, d in enumerate(v0.shape)]
            t = W.new(sh)
            W.step('FILL', [], [t], int(np.prod(sh)), 0)
            W.nd('ACC', View(t.buf, v0.shape, [0 if i in ax else s for i, s in enumerate(t.stride)]), v0)
            if op == 'ReduceMean':
                t = W.nd('MUL', W.new(sh), t, W.const(np.float32(np.prod(sh) / np.prod(v0.shape)).reshape([1] * len(sh))))
            r = reshape(W, t, out.shape)
        elif op == 'Softmax':
            assert a.get('axis', -1) % out.ndim == out.ndim - 1
            x = W.plain(v0)
            r = W.new(out.shape)
            W.step('SOFTMAX', [x], [r], int(np.prod(x.shape)) // x.shape[-1], x.shape[-1])
        elif op in ('GRU', 'LSTM'):
            lower_rnn(W, V, val, const, get, n, v0, op)
            continue
        else:
            raise NotImplementedError(op)
        assert r.shape == out.shape, (op, r.shape, out.shape)
        V[n.o[0]] = r
    return W, V


def reshape(W, v, shape):
    shape = tuple(int(d) for d in shape)
    if v.plain():
        return View(v.buf, shape, None, v.off)
    src, out, st, i = v.full(), [], [], 0  # try to keep the view: each new axis has to come from one group of old axes
    dims = [d for d in shape if d != 1]
    try:
        k = 0
        while k < len(dims):
            grp, need = [src[i]], [dims[k]]
            i += 1
            k += 1
            while np.prod([d for d, _ in grp]) != np.prod(need):
                if np.prod([d for d, _ in grp]) < np.prod(need):
                    grp.append(src[i])
                    i += 1
                else:
                    need.append(dims[k])
                    k += 1
            if any(p[1] != q[0] * q[1] for p, q in zip(grp, grp[1:])):
                raise IndexError
            s = grp[-1][1] * int(np.prod(need))
            for d in need:
                s //= d
                st.append(s)
        it = iter(st)
        return View(v.buf, shape, [1 if d == 1 else next(it) for d in shape], v.off)
    except IndexError:
        return View(W.plain(v).buf, shape) if not v.plain() else v


def padded(W, v, before, after):
    """The border is zero from the start and nobody writes there, so only the middle is copied."""
    sh = [d + int(p) + int(q) for d, p, q in zip(v.shape, before, after)]
    lo = [max(0, -int(p)) for p in before]
    order = sorted(range(len(sh)), key=lambda i: (-v.stride[i], i))
    st, n = [0] * len(sh), 1
    for i in order[::-1]:
        st[i] = n
        n *= sh[i]
    b = W.buffer(n)
    W.keep.add(b)
    core = [min(d, d + int(p), d + int(q), d + int(p) + int(q)) for d, p, q in zip(v.shape, before, after)]
    W.nd('COPY', View(b, core, st, sum(max(0, int(p)) * s for p, s in zip(before, st))), View(v.buf, core, v.stride, v.off + sum(a * s for a, s in zip(lo, v.stride))))
    return View(b, sh, st)


def lower_conv(W, x, w, b, a):
    flat = len(x.shape) == 3
    if flat:
        x = View(x.buf, x.shape[:2] + (1,) + x.shape[2:], x.stride[:2] + (1,) + x.stride[2:], x.off)
        w = spread(w, a.get('dilations', [1])[0])[:, :, None]
        a = {'strides': [1, a.get('strides', [1])[0]], 'pads': [0, a.get('pads', [0, 0])[0], 0, a.get('pads', [0, 0])[1]], 'group': a.get('group', 1)}
    assert flat or max(a.get('dilations', [1])) == 1
    (sh, sw), p, g = a.get('strides', [1, 1]), a.get('pads', [0] * 4), a.get('group', 1)
    if any(p):
        x = padded(W, x, [0, 0, p[0], p[1]], [0, 0, p[2], p[3]])
    N, C, H, X = x.shape
    O, ic, kh, kw = w.shape
    oh, ow = (H - kh) // sh + 1, (X - kw) // sw + 1
    assert N == 1
    if g == C and O == C and kh == 1 and oh == H:  # every channel on its own, with the channels side by side in memory
        if x.stride[1] != 1 or (H > 1 and x.stride[2] != X * C) or x.stride[3] != C:
            t = View(W.buffer(H * X * C), (1, C, H, X), (H * X * C, 1, X * C, C))
            x = W.nd('COPY', t, x)
        r = View(W.buffer(oh * ow * C), (1, C, oh, ow), (oh * ow * C, 1, ow * C, C))
        W.step('DEPTH', [x, W.const(w[:, 0, 0].T), W.const(b if b is not None else np.zeros(C))], [r], oh, ow, X, C, kw, sw)
    else:
        assert g == 1
        k = ic * kh * kw
        if kh == 1 and x.stride[1] == 1 and x.stride[3] == C:  # neighbours lie side by side already
            rows = View(x.buf, (oh, ow, k), (x.stride[2] * sh, sw * C, 1), x.off)
            if oh == 1:
                rows = View(x.buf, (ow, k), (sw * C, 1), x.off)
            w = w[:, :, 0].transpose(0, 2, 1)
        else:
            rows = View(x.buf, (oh, ow, ic, kh, kw), (x.stride[2] * sh, x.stride[3] * sw, x.stride[1], x.stride[2], x.stride[3]), x.off)
            rows = W.nd('COPY', W.new(rows.shape), rows)
            rows = View(rows.buf, (oh * ow, k), None, rows.off)
        y = W.dense(rows, w.reshape(O, k).T, b)
        r = View(y.buf, (1, O, oh, ow), (oh * ow * O, 1, ow * O, O))
    return View(r.buf, (1, O, ow), (r.stride[0], 1, O)) if flat else r


def lower_product(W, x, y, shape):
    """Two matrices that both depend on the sound."""
    lead = shape[:-2]
    M, K, N = shape[-2], x.shape[-1], shape[-1]
    sx, sy = spread_to(View(x.buf, x.shape[:-2] or (1,), x.stride[:-2] or (1,)), lead or (1,)), spread_to(View(y.buf, y.shape[:-2] or (1,), y.stride[:-2] or (1,)), lead or (1,))
    if x.stride[-1] != 1 and K > 1:
        x = W.plain(x)
        sx = spread_to(View(x.buf, x.shape[:-2] or (1,), x.stride[:-2] or (1,)), lead or (1,))
    if not (y.stride[-2] == 1 or y.stride[-1] == 1 or K == 1 or N == 1):
        y = W.plain(y)
        sy = spread_to(View(y.buf, y.shape[:-2] or (1,), y.stride[:-2] or (1,)), lead or (1,))
    r = W.new(shape)
    for ix in np.ndindex(*(lead or (1,))):
        ox, oy = x.off + sum(i * s for i, s in zip(ix, sx)), y.off + sum(i * s for i, s in zip(ix, sy))
        dst = View(r.buf, (M, N), None, r.off + (sum(i * s for i, s in zip(ix, r.stride)) if lead else 0))
        if y.stride[-1] == 1 and not (N == 1 and y.stride[-2] == 1):  # rows of y, weighted and added
            W.step('MIX', [View(x.buf, (1,), (1,), ox), View(y.buf, (1,), (1,), oy)], [dst], M, K, N, x.stride[-2] if M > 1 else 0, y.stride[-2])
        else:
            W.step('DOT', [View(x.buf, (1,), (1,), ox), View(y.buf, (1,), (1,), oy)], [dst], M, K, N, x.stride[-2] if M > 1 else 0, y.stride[-1])
    return r


def lower_rnn(W, V, val, const, get, n, x, op):
    T, B, I = x.shape
    H, D, G = n.a['hidden_size'], val[n.i[1]].shape[0], 3 if op == 'GRU' else 4
    x = W.plain(x)
    Y = W.new((T, D, B, H))
    state = []
    for k in (5, 6)[:G - 2]:
        s = W.new((D, B, H))
        if len(n.i) > k and n.i[k]:
            W.nd('COPY', s, get(n.i[k]))
        else:
            W.step('FILL', [], [s], D * B * H, 0)
        state.append(s)
    w, r, b = (val[i] for i in n.i[1:4])
    for d in range(D):
        if op == 'GRU':
            bias = [W.const(b[d][:G * H]), W.const(b[d][G * H:])]
        else:
            bias = [W.const(b[d][:G * H] + b[d][G * H:])]
        for q in range(B):  # each one alone: x of (T, B, I), read with a stride
            W.step(op, [View(x.buf, (1,), (1,), x.off + q * I), W.matrix(w[d].T), W.matrix(r[d].T), *bias, *[View(s.buf, (1,), (1,), d * B * H + q * H) for s in state]],
                   [View(Y.buf, (1,), (1,), d * B * H + q * H), View(state[0].buf, (1,), (1,), d * B * H + q * H)], T, I, H, B * I, D * B * H, d)
    for o, v in zip(n.o, [Y, *state]):
        if o:
            V[o] = v


def place(W, last):
    """Where every buffer lives. Buffers that are not needed at the same time share memory. last: buffers that have to survive to the end."""
    n = len(W.size)
    first, end = [1 << 30] * n, [-1] * n
    for t, (_, rd, wr, _) in enumerate(W.steps):
        for v in rd + wr:
            first[v.buf], end[v.buf] = min(first[v.buf], t), max(end[v.buf], t)
    for b in last | W.keep:
        first[b], end[b] = -1, 1 << 30
    at, top, live = {}, 0, []
    up = lambda k: (k + 15) // 16 * 16
    base = up(up(W.np) + W.nw)
    for b in sorted((b for b in range(2, n) if end[b] >= 0), key=lambda b: (first[b], -W.size[b])):
        live = [q for q in live if end[q] >= first[b]]
        spot = 0
        for q in sorted(live, key=lambda q: at[q]):
            if at[q] - spot >= up(W.size[b]):
                break
            spot = max(spot, at[q] + up(W.size[q]))
        at[b] = spot
        live.append(b)
        top = max(top, spot + up(W.size[b]))
    return {0: up(W.np), 1: 0, **{b: o + base for b, o in at.items()}}, base + top


def pack(a, half):
    """(kind, bytes): whole numbers as 8 bit, others as 16 bit or 32 bit floats"""
    if a.size > 64 and (a == np.round(a)).all() and np.abs(a).max() <= 127:
        return 2, a.astype(np.int8).tobytes()
    return (1, a.astype(np.float16).tobytes()) if half and a.size > 64 else (0, a.tobytes())


def write(path, W, V, ins, outs, half):
    last = {V[o].buf for o in outs}
    at, total = place(W, last)
    pos = lambda v: at[v.buf] + v.off
    prog = []
    for op, rd, wr, args in W.steps:
        body = [pos(v) for v in wr] + [pos(v) for v in rd] + [int(x) for x in args]
        prog += [op, len(body) + 2, *body]
    prog += [0, 2]
    out = [b'OSPN', struct.pack('<6i', 2, len(prog), total, at[0] + W.nw, len(W.weights) + len(W.mats) + 1, W.np)]
    names = [(k, V[k]) for k in ins] + [(k, V[k]) for k in outs]
    out.append(struct.pack('<i', len(names)))
    for k, v in names:
        d = (list(v.shape) + [1] * 6)[:6] if len(v.shape) <= 6 else None
        s = (list(v.stride) + [0] * 6)[:6]
        out.append(struct.pack('<24s13i', k.encode(), pos(v), *d, *s))
    for a in W.mats + [np.zeros(at[0] - W.np, np.float32)] + W.weights:
        k, b = pack(a, half)
        out.append(struct.pack('<2i', k, a.size) + b + b'\0' * (-len(b) % 4))
    out.append(np.array(prog, '<i4').tobytes())
    Path(path).write_bytes(b''.join(out))
    return len(W.steps), total, sum(map(len, out))


def convert(src, dst, feed, rings=(), half=True, swap=None, **more):
    """swap: {old: new} for sizes that are written into the model as numbers, such as how far back it remembers"""
    g = load(src)
    simplify(g)
    for n in g.n if swap else []:
        v = n.a.get('value')
        if n.op == 'Constant' and np.asarray(v).dtype == np.int64:
            n.a['value'] = np.vectorize(lambda q: int(np.sign(q)) * swap.get(abs(int(q)), abs(int(q))), otypes=[np.int64])(v)
    val, const = trace(g, feed)
    W, V = lower(g, val, const, rings)
    ins = [n for n, _ in g.i if n not in g.w]
    outs = [n for n, _ in g.o]
    for k, a in more.items():  # extra numbers for the host
        V[k] = W.const(a)
        outs.append(k)
    for o in outs:  # results the host reads or copies back
        if o not in V:
            V[o] = W.const(val[o])
    r = write(dst, W, V, ins, outs, half)
    return g, val, r
