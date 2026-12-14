"""Finite-element side of the Trellis Cam mount FEA (scikit-fem).

Linear elasticity, quadratic (P2, 10-node) tetrahedra on the gmsh mesh.
Bolt loads are applied as surface tractions:
  * in-plane bolt force on finger i -> cosine bearing pressure on the half of
    the hole wall that the bolt presses on, p(th) = p0 cos(th), |th| < 90 deg
  * bolt-axis (Y) force -> uniform pressure on the contact annulus of each
    finger face that the mating prongs push on
  * moment about the bolt axis -> uniform tangential (friction) traction on
    all finger-face contact annuli
  * moments about the two axes normal to the bolt -> opposite in-plane
    bearing forces on the fingers (couple across the finger spacing)
  * clamp squeeze -> pressure on the outer-face annuli + prescribed inward
    displacement (gap closing onto the arm's middle prong) of the inner-face
    annuli (normal component only; frictionless)
Every traction is rescaled numerically so its resultant is exact.
"""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from skfem import (Basis, ElementTetP2, ElementVector, FacetBasis, Functional, LinearForm, MeshTet,
                   asm, condense)
from skfem.helpers import dot
from skfem.models.elasticity import lame_parameters, linear_elasticity


class MountFEA:
    def __init__(self, pts, tets, region, E=2000.0, nu=0.38):
        self.region = region
        self.mesh = MeshTet(np.ascontiguousarray(pts.T), np.ascontiguousarray(tets.T))
        self.e = ElementVector(ElementTetP2())
        self.ib = Basis(self.mesh, self.e, intorder=2)
        self.E, self.nu = E, nu
        lam, mu = lame_parameters(E, nu)
        self.lam, self.mu = lam, mu
        self._perm, self._coords = self._blocked_perm()
        self.Kb = self._assemble_blocked()  # stiffness in node-blocked order (see _blocked_perm)
        self._classify_facets()
        self._fact = {}

    # ------------------------------------------------------------------ facets
    def _classify_facets(self):
        m, R = self.mesh, self.region
        bf = m.boundary_facets()
        P = m.p
        tri = m.facets[:, bf]
        a, b, c = P[:, tri[0]], P[:, tri[1]], P[:, tri[2]]
        nrm = np.cross((b - a).T, (c - a).T).T
        area = 0.5 * np.linalg.norm(nrm, axis=0)
        nrm = nrm / np.maximum(2 * area, 1e-30)
        # orient outward: compare with the owning tet's centroid
        t2f = m.f2t[0, bf]
        cen_t = P[:, m.t[:, t2f]].mean(axis=1)
        mid = (a + b + c) / 3
        flip = np.einsum("ij,ij->j", nrm, mid - cen_t) < 0
        nrm[:, flip] *= -1
        self.bf, self.bf_mid, self.bf_n, self.bf_area = bf, mid, nrm, area
        tol = 1e-3
        fixed = np.zeros(len(bf), bool)
        for ax, val in R.fixed_planes:
            fixed |= np.all(np.abs(P[ax, tri] - val) < tol, axis=0)
        self.fixed_facets = bf[fixed]
        self.fixed_mask = fixed
        # bolt-axis geometry (axis along Y): refine the nominal centre by a circle fit
        # to the hole-wall facets (the scad's mount_p can be off by the 0.3 mm finger overhang)
        bx, bz = R.bolt[0], R.bolt[2]
        yband = np.zeros(len(bf), bool)
        for fy in R.finger_y:
            yband |= (mid[1] > fy - R.prong_t / 2) & (mid[1] < fy + R.prong_t / 2)
        for _ in range(2):
            rv = np.sqrt((P[0, tri] - bx) ** 2 + (P[2, tri] - bz) ** 2)
            cand = yband & np.all(rv < R.hole_r + 1.0, axis=0) & (np.abs(nrm[1]) < 0.3)
            if cand.sum() < 6:
                break
            xs, zs = mid[0, cand], mid[2, cand]
            Am = np.c_[2 * xs, 2 * zs, np.ones_like(xs)]
            sol = np.linalg.lstsq(Am, xs ** 2 + zs ** 2, rcond=None)[0]
            bx, bz = sol[0], sol[1]
        self.hole_fit = (bx, bz, float(np.sqrt(sol[2] + bx ** 2 + bz ** 2)) if cand.sum() >= 6 else None)
        R.bolt = np.array([bx, R.bolt[1], bz])
        rho_v = np.sqrt((P[0, tri] - bx) ** 2 + (P[2, tri] - bz) ** 2)
        self.hole = {}
        self.face = {}
        for i, fy in enumerate(R.finger_y):
            iny = (mid[1] > fy - R.prong_t / 2 - tol) & (mid[1] < fy + R.prong_t / 2 + tol)
            hole = iny & np.all(rho_v < R.hole_r + 0.25, axis=0) & (np.abs(nrm[1]) < 0.3)
            self.hole[i] = bf[hole]
            for s in (-1, 1):
                yf = fy + s * R.prong_t / 2
                on = np.all(np.abs(P[1, tri] - yf) < tol, axis=0) & (nrm[1] * s > 0.9)
                self.face[(i, s)] = (bf[on], rho_v.mean(axis=0)[on])
        self.loaded_mask = np.zeros(len(bf), bool)

    def annulus(self, i, s, r_out):
        f, rho = self.face[(i, s)]
        return f[(rho > self.region.hole_r - 0.05) & (rho <= r_out)]

    # ------------------------------------------------------------------ loads
    def _traction_vec(self, facets, tfun):
        """Load vector + exact resultant force/moment of traction tfun(x, n)->(3,...)."""
        if len(facets) == 0:
            return np.zeros(self.ib.N), np.zeros(3), np.zeros(3)
        fb = FacetBasis(self.mesh, self.e, facets=facets, intorder=3)

        @LinearForm
        def lf(v, w):
            return dot(tfun(w.x, w.n), v)

        f = asm(lf, fb)
        res = np.array([asm(Functional(lambda w, k=k: tfun(w.x, w.n)[k]), fb) for k in range(3)])
        b = self.region.bolt

        def mom(k):
            def g(w):
                t = tfun(w.x, w.n)
                r = [w.x[j] - b[j] for j in range(3)]
                cr = [r[1] * t[2] - r[2] * t[1], r[2] * t[0] - r[0] * t[2], r[0] * t[1] - r[1] * t[0]]
                return cr[k]
            return g

        momv = np.array([asm(Functional(mom(k)), fb) for k in range(3)])
        return f, res, momv

    def bearing(self, i, F):
        """In-plane (XZ) force F (3-vector, y ignored) on finger i, cosine bearing on the hole wall."""
        F = np.array([F[0], 0.0, F[2]])
        mag = np.linalg.norm(F)
        if mag < 1e-12:
            return np.zeros(self.ib.N)
        d = F / mag
        if len(self.hole[i]) == 0:
            raise RuntimeError(f"no hole facets found for finger {i}")

        def t(x, n):
            w = np.maximum(0.0, -(n[0] * d[0] + n[2] * d[2]))
            return np.array([-w * n[0], -w * n[1], -w * n[2]])

        f, res, _ = self._traction_vec(self.hole[i], t)
        return f * (mag / np.dot(res, d))

    def face_pressure(self, i, s, P_total, r_out):
        """Pressure on the face of finger i whose outward normal is s*Y; resultant P_total (N, >0 pushes in)."""
        if abs(P_total) < 1e-12:
            return np.zeros(self.ib.N)
        fac = self.annulus(i, s, r_out)

        def t(x, n):
            return np.array([-n[0], -n[1], -n[2]]) * np.ones_like(x[0])

        f, res, _ = self._traction_vec(fac, t)
        return f * (P_total / abs(res[1]))

    def friction_torque(self, My, r_out):
        """Moment about +Y (through the bolt) as uniform tangential traction on all contact annuli."""
        if abs(My) < 1e-12:
            return np.zeros(self.ib.N)
        b = self.region.bolt
        fac = np.concatenate([self.annulus(i, s, r_out) for i in range(len(self.region.finger_y)) for s in (-1, 1)])

        def t(x, n):
            rx, rz = x[0] - b[0], x[2] - b[2]
            rr = np.sqrt(rx ** 2 + rz ** 2) + 1e-12
            # e_theta for rotation about +Y: (r x t)_y = rz*tx - rx*tz > 0
            return np.array([rz / rr, 0 * rr, -rx / rr])

        f, _, mom = self._traction_vec(fac, t)
        return f * (My / mom[1])

    def bolt_load(self, F, M, r_out):
        """Force F and moment M (about the bolt centre) exerted by the arm on the fingers."""
        R = self.region
        n = len(R.finger_y)
        yc = np.mean(R.finger_y)
        yp = np.array(R.finger_y) - yc
        f = np.zeros(self.ib.N)
        m_perp = np.array([M[0], 0.0, M[2]])
        couple = np.cross(m_perp, [0, 1, 0]) / max(np.sum(yp ** 2), 1e-9)
        for i in range(n):
            Fi = np.array([F[0], 0, F[2]]) / n + yp[i] * couple
            f += self.bearing(i, Fi)
            # axial (Y) force: pressure on the faces whose outward normal opposes it
            s = -1 if F[1] > 0 else 1
            f += self.face_pressure(i, s, abs(F[1]) / n, r_out)
        f += self.friction_torque(M[1], r_out)
        return f

    # ------------------------------------------------------------------ BCs / solve
    def dirichlet(self, clamp=None):
        """clamp = None or dict(delta=mm inward, r_out=mm).  Returns (D dofs, values)."""
        fixed = self.ib.get_dofs(facets=self.fixed_facets).all()
        D = [fixed]
        vals = [np.zeros(len(fixed))]
        if clamp is not None:
            R = self.region
            yc = np.mean(R.finger_y)
            for i, fy in enumerate(R.finger_y):
                side = np.sign(round(fy - yc, 6))
                faces = [(-side,)] if side != 0 else [(-1,), (1,)]
                for (s,) in faces:
                    fac = self.annulus(i, int(s), clamp["r_out"])
                    dy = self.ib.get_dofs(facets=fac).all("u^2")
                    D.append(dy)
                    vals.append(np.full(len(dy), -side * clamp["delta"]))
        D = np.concatenate(D)
        vals = np.concatenate(vals)
        D, idx = np.unique(D, return_index=True)
        return D, vals[idx]

    def _blocked_perm(self):
        """perm[3*s + c] = scikit-fem vector dof of scalar P2 dof s, component c."""
        self.sb = Basis(self.mesh, ElementTetP2(), intorder=2)
        perm = np.empty(self.ib.N, dtype=np.int64)
        for c in range(3):
            perm[3 * self.sb.nodal_dofs[0] + c] = self.ib.nodal_dofs[c]
            perm[3 * self.sb.edge_dofs[0] + c] = self.ib.edge_dofs[c]
        assert len(np.unique(perm)) == self.ib.N
        m = self.mesh
        ns = self.sb.N
        coords = np.empty((ns, 3))
        coords[self.sb.nodal_dofs[0]] = m.p.T
        coords[self.sb.edge_dofs[0]] = m.p[:, m.edges].mean(axis=1).T
        return perm, coords

    def _assemble_blocked(self, chunk=8000):
        """Vectorised P2 elasticity stiffness, node-blocked dof numbering 3*s + c."""
        sb = self.sb
        lam, mu = self.lam, self.mu
        nel = self.mesh.t.shape[1]
        nb = len(sb.basis)
        # grads: (nb, 3, nel, nq)
        G = np.stack([sb.basis[a][0].grad for a in range(nb)])
        dx = sb.dx  # (nel, nq)
        edofs = sb.element_dofs  # (nb, nel)
        N = 3 * sb.N
        K = None
        I3 = np.eye(3)
        for e0 in range(0, nel, chunk):
            e1 = min(nel, e0 + chunk)
            g = np.transpose(G[:, :, e0:e1, :], (2, 3, 0, 1))  # (e, q, a, i)
            w = dx[e0:e1]
            Kl = lam * np.einsum("eqai,eqbj,eq->eaibj", g, g, w, optimize=True)
            Kl += mu * np.einsum("eqaj,eqbi,eq->eaibj", g, g, w, optimize=True)
            Kl += mu * np.einsum("eqak,eqbk,eq,ij->eaibj", g, g, w, I3, optimize=True)
            gd = (3 * edofs[:, e0:e1].T[:, :, None] + np.arange(3)).reshape(e1 - e0, nb * 3)  # (e, 3nb)
            Kc = sp.coo_matrix((Kl.reshape(e1 - e0, -1).ravel(),
                                (np.repeat(gd, nb * 3, axis=1).ravel(), np.tile(gd, (1, nb * 3)).ravel())),
                               shape=(N, N)).tocsr()
            K = Kc if K is None else K + Kc
            del Kl, Kc
        K.sum_duplicates()
        return K

    def solve(self, f, bc_key, clamp=None, rtol=1e-6):
        """Solve K u = f with the Dirichlet set of `clamp` by AMG-preconditioned CG.

        The preconditioner is cached per bc_key (same DOF set); prescribed
        values are recomputed every call (symmetric elimination)."""
        from fea_amg import SAAMG, pcg, rigid_body_modes
        D, vals = self.dirichlet(clamp)
        N = self.ib.N
        perm = self._perm
        inv = np.empty(N, dtype=np.int64); inv[perm] = np.arange(N)
        Db = inv[D]
        if bc_key not in self._fact:
            mask = np.zeros(N, bool); mask[Db] = True
            keep = sp.diags((~mask).astype(float))
            Ab = (keep @ self.Kb @ keep + sp.diags(mask.astype(float))).tocsr()
            B = rigid_body_modes(self._coords)
            B[mask] = 0.0
            amg = SAAMG(Ab, B)
            self._fact[bc_key] = (Db.copy(), Ab, amg.aspreconditioner(), len(amg.levels))
        D0, Ab, M, nlev = self._fact[bc_key]
        assert len(D0) == len(Db) and np.all(D0 == Db)
        u0 = np.zeros(N); u0[Db] = vals
        rhs = f[perm] - self.Kb @ u0
        rhs[Db] = vals
        x, its = pcg(Ab, rhs, M, rtol=rtol)
        u = np.empty(N); u[perm] = x
        self.last_iterations = its
        return u

    # ------------------------------------------------------------------ stress
    def stress_vertices(self, u):
        """Stress tensor at every element vertex (unaveraged) and nodal-averaged.

        Returns (S_ev [3,3,nel,4], S_node [3,3,nverts])."""
        Xv = np.array([[0.0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
        bv = Basis(self.mesh, self.e, quadrature=(Xv, np.ones(4) / 24))
        G = bv.interpolate(u).grad  # (3,3,nel,4)
        eps = 0.5 * (G + np.swapaxes(G, 0, 1))
        tr = np.einsum("ii...", eps)
        S = 2 * self.mu * eps
        for k in range(3):
            S[k, k] += self.lam * tr
        nv = self.mesh.p.shape[1]
        t = self.mesh.t  # (4, nel)
        idx = t.T.ravel()  # element-major, vertex-minor -> matches S[a, b].ravel()
        cnt = np.bincount(idx, minlength=nv)
        acc = np.empty((3, 3, nv))
        for a in range(3):
            for b in range(a, 3):
                acc[a, b] = np.bincount(idx, weights=S[a, b].ravel(), minlength=nv) / cnt
                acc[b, a] = acc[a, b]
        return S, acc

    def displacement_vertices(self, u):
        return u[self.ib.nodal_dofs].T  # (nverts, 3)


def von_mises(S):
    s = S
    return np.sqrt(0.5 * ((s[0, 0] - s[1, 1]) ** 2 + (s[1, 1] - s[2, 2]) ** 2 + (s[2, 2] - s[0, 0]) ** 2)
                   + 3 * (s[0, 1] ** 2 + s[1, 2] ** 2 + s[0, 2] ** 2))


def principal(S):
    """Eigenvalues (ascending) of stress tensors S[3,3,...] -> (...,3)."""
    A = np.moveaxis(S, (0, 1), (-2, -1))
    return np.linalg.eigvalsh(A)


def layer_components(S, nrm):
    """Interlayer normal stress, interlayer shear and in-plane principal stresses.

    nrm = layer normal (print Z) in case coordinates."""
    n = np.asarray(nrm, float) / np.linalg.norm(nrm)
    # basis of the layer plane
    a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    e1 = np.cross(n, a); e1 /= np.linalg.norm(e1)
    e2 = np.cross(n, e1)
    Q = np.stack([e1, e2, n])  # rows: print x, y, z
    Sp = np.einsum("ia,ab...,jb->ij...", Q, S, Q)
    sn = Sp[2, 2]
    tau = np.sqrt(Sp[0, 2] ** 2 + Sp[1, 2] ** 2)
    sxx, syy, sxy = Sp[0, 0], Sp[1, 1], Sp[0, 1]
    c = 0.5 * (sxx + syy); r = np.sqrt((0.5 * (sxx - syy)) ** 2 + sxy ** 2)
    return sn, tau, c + r, c - r
