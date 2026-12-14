"""Minimal smoothed-aggregation AMG preconditioner for 3D elasticity (numpy/scipy only).

scipy's SuperLU is far too slow on 3D quadratic-tet systems (> 10 min at
40k DOF), and pyamg is not installed, so this is a compact SA-AMG in the
spirit of Vanek/Mandel/Brezina: node aggregation, tentative prolongator
from the 6 rigid-body modes, Jacobi-smoothed prolongator, Chebyshev
smoother, V-cycle, dense Cholesky on the coarsest level.  Used as the
preconditioner of conjugate gradients (scipy.sparse.linalg.cg).
"""
from __future__ import annotations

import numpy as np
import scipy.linalg as sla
import scipy.sparse as sp
import scipy.sparse.linalg as spla


def rigid_body_modes(coords):
    """coords (n,3) -> B (3n, 6), node-blocked dof ordering [u0x,u0y,u0z,u1x,...]."""
    c = coords - coords.mean(axis=0)
    n = len(c)
    B = np.zeros((n, 3, 6))
    B[:, 0, 0] = 1; B[:, 1, 1] = 1; B[:, 2, 2] = 1
    x, y, z = c.T
    B[:, 1, 3], B[:, 2, 3] = -z, y
    B[:, 0, 4], B[:, 2, 4] = z, -x
    B[:, 0, 5], B[:, 1, 5] = -y, x
    return B.reshape(3 * n, 6)


def _spectral_radius(A, Dinv, iters=15, seed=0):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(A.shape[0])
    lam = 1.0
    for _ in range(iters):
        y = Dinv * (A @ x)
        lam = np.linalg.norm(y) / max(np.linalg.norm(x), 1e-300)
        x = y / max(np.linalg.norm(y), 1e-300)
    return lam * 1.05


def _aggregate(G):
    """Greedy aggregation on a symmetric node graph (CSR, no self loops needed)."""
    n = G.shape[0]
    indptr, indices = G.indptr, G.indices
    agg = -np.ones(n, dtype=np.int64)
    na = 0
    # pass 1: root nodes whose whole neighbourhood is free
    for i in range(n):
        if agg[i] >= 0:
            continue
        nb = indices[indptr[i]:indptr[i + 1]]
        if np.all(agg[nb] < 0):
            agg[nb] = na
            agg[i] = na
            na += 1
    # pass 2: attach leftovers to a neighbouring aggregate
    left = np.where(agg < 0)[0]
    for i in left:
        nb = indices[indptr[i]:indptr[i + 1]]
        a = agg[nb]
        a = a[a >= 0]
        if len(a):
            agg[i] = a[0]
    # pass 3: isolated leftovers
    for i in np.where(agg < 0)[0]:
        agg[i] = na
        na += 1
    return agg, na


class Level:
    pass


class SAAMG:
    def __init__(self, A, B, bs=3, max_coarse=1500, theta=0.02, max_levels=8, cheb_degree=3):
        A = A.tocsr()
        self.levels = []
        self.cheb_degree = cheb_degree
        while True:
            L = Level()
            L.A = A
            d = A.diagonal().copy()
            d[d == 0] = 1.0
            L.Dinv = 1.0 / d
            L.rho = _spectral_radius(A, L.Dinv)
            self.levels.append(L)
            n = A.shape[0]
            if n <= max_coarse or len(self.levels) >= max_levels:
                break
            nn = n // bs
            # node strength graph from block Frobenius norms
            Ac = A.tocoo()
            r, c = Ac.row // bs, Ac.col // bs
            S = sp.csr_matrix((Ac.data ** 2, (r, c)), shape=(nn, nn))
            S.sum_duplicates()
            dg = np.sqrt(np.maximum(S.diagonal(), 1e-300))
            S = S.tocoo()
            # strength: ||A_ij|| >= theta * sqrt(||A_ii|| ||A_jj||)
            keep = (S.row != S.col) & (np.sqrt(S.data) >= theta * np.sqrt(dg[S.row] * dg[S.col]))
            G = sp.csr_matrix((np.ones(keep.sum()), (S.row[keep], S.col[keep])), shape=(nn, nn))
            agg, na = _aggregate(G)
            # tentative prolongator from the near-null space
            k = B.shape[1]
            order = np.argsort(agg, kind="stable")
            bounds = np.searchsorted(agg[order], np.arange(na + 1))
            rows, cols, vals = [], [], []
            Bc = np.zeros((na * k, k))
            for a in range(na):
                nodes = order[bounds[a]:bounds[a + 1]]
                dofs = (nodes[:, None] * bs + np.arange(bs)).ravel()
                Q, Rr = np.linalg.qr(B[dofs], mode="reduced")
                m = Q.shape[1]
                rows.append(np.repeat(dofs, m)); cols.append(np.tile(a * k + np.arange(m), len(dofs)))
                vals.append(Q.ravel())
                Bc[a * k:a * k + m] = Rr
            T = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, na * k))
            # drop empty coarse columns (aggregates with < 2 nodes)
            nzc = np.unique(T.indices)
            T = T[:, nzc]
            Bc = Bc[nzc]
            omega = 4.0 / 3.0 / L.rho
            P = T - omega * sp.diags(L.Dinv) @ (A @ T)
            P = P.tocsr()
            L.P = P
            L.R = P.T.tocsr()
            A = (L.R @ A @ P).tocsr()
            B = Bc
        last = self.levels[-1]
        Ad = last.A.toarray()
        Ad = 0.5 * (Ad + Ad.T)
        self.coarse = sla.cho_factor(Ad + 1e-12 * np.trace(Ad) / len(Ad) * np.eye(len(Ad)))

    def _smooth(self, L, b, x):
        # Chebyshev on D^-1 A over [rho/30, rho]
        lmax, lmin = L.rho, L.rho / 30.0
        theta = 0.5 * (lmax + lmin); delta = 0.5 * (lmax - lmin)
        sigma = theta / delta
        rho_k = 1.0 / sigma
        r = L.Dinv * (b - L.A @ x)
        dvec = r / theta
        x = x + dvec
        for _ in range(self.cheb_degree - 1):
            rho_new = 1.0 / (2 * sigma - rho_k)
            r = L.Dinv * (b - L.A @ x)
            dvec = rho_new * rho_k * dvec + 2 * rho_new / delta * r
            x = x + dvec
            rho_k = rho_new
        return x

    def vcycle(self, b, lev=0):
        L = self.levels[lev]
        if lev == len(self.levels) - 1:
            return sla.cho_solve(self.coarse, b)
        x = self._smooth(L, b, np.zeros_like(b))
        rc = L.R @ (b - L.A @ x)
        x = x + L.P @ self.vcycle(rc, lev + 1)
        x = self._smooth(L, b, x)
        return x

    def aspreconditioner(self):
        n = self.levels[0].A.shape[0]
        return spla.LinearOperator((n, n), matvec=lambda b: self.vcycle(np.asarray(b).ravel()))


def pcg(A, b, M, x0=None, rtol=1e-8, maxiter=800):
    it = [0]

    def cb(_):
        it[0] += 1
    try:
        x, info = spla.cg(A, b, x0=x0, rtol=rtol, maxiter=maxiter, M=M, callback=cb)
    except TypeError:  # older scipy
        x, info = spla.cg(A, b, x0=x0, tol=rtol, maxiter=maxiter, M=M, callback=cb)
    if info != 0:
        raise RuntimeError(f"CG did not converge (info={info}, {it[0]} iterations)")
    return x, it[0]
