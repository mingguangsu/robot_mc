"""
Overmodulation I region: actual SVPWM output trajectory
= intersection of target circle (ideal) and hexagon boundary
"""
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.patches import RegularPolygon
import matplotlib

matplotlib.rcParams['font.size'] = 11

# ── Parameters ──
Vdc = 1.0
R_inscribed = Vdc / np.sqrt(3)       # 1/√3 ≈ 0.5774
R_vertex    = 2 * Vdc / 3            # 2/3   ≈ 0.6667

# ── Overscale target circle (overmodulation I region: e.g. m=1.08 in "inscribed=1" units)
m_target = 1.08                 # >1 = overmodulation I, <1 = linear only
R_target = R_inscribed * m_target   # ~0.6235, between inscribed and vertex

# ── Hexagon boundary function ──
def hexagon_radius(theta):
    """
    Distance from origin to hexagon edge along angle theta.
    The hexagon has vertices at 30°, 90°, 150°, 210°, 270°, 330°.
    For a hexagon with flat-top orientation (vertex at 30° as in SVPWM).
    Edge equation: |alpha| < Vdc/3  →  r = Vdc/(3*cos(theta)) for -30°..+30°
    rotated by 60° for each sector.
    """
    # Normalise theta into [0, 2π]
    theta = theta % (2 * np.pi)
    # Map into first 60° sector: [0, π/3]
    sector = int(theta // (np.pi / 3))
    theta_local = theta - sector * (np.pi / 3)  # [0, 60°]

    # Within a sector [0, 60°], the hexagon edge distance is:
    # The edge connects (R_vertex, 0) to (R_vertex*cos60, R_vertex*sin60) in local frame
    # Equation: R(θ) = R_inscribed / cos(θ - 30°)
    theta_mid = theta_local - np.pi / 6   # [-30°, +30°] relative to mid-sector
    return R_inscribed / np.cos(theta_mid)

# ── Actual trajectory ──
thetas = np.linspace(0, 2*np.pi, 720)

# Target (ideal commanded) vector
target_r = np.full_like(thetas, R_target)

# Hexagon boundary at each angle
hex_r = np.array([hexagon_radius(t) for t in thetas])

# Actual output = min(target, hexagon boundary)
actual_r = np.minimum(target_r, hex_r)

# ── Hexagon vertices & edges ──
angles_v = np.pi/6 + np.arange(6) * np.pi/3   # 30°, 90°, 150°, 210°, 270°, 330°
vx = R_vertex * np.cos(angles_v)
vy = R_vertex * np.sin(angles_v)
# Close polygon
vx_closed = np.append(vx, vx[0])
vy_closed = np.append(vy, vy[0])

# ── Inscribed circle ──
theta_circle = np.linspace(0, 2*np.pi, 360)
cix = R_inscribed * np.cos(theta_circle)
ciy = R_inscribed * np.sin(theta_circle)

# ── Actual trajectory in Cartesian ──
ax_pts = actual_r * np.cos(thetas)
ay_pts = actual_r * np.sin(thetas)

# ── Plot ──
fig, axes = plt.subplots(1, 3, figsize=(21, 7))

# ────── Panel 1: Geometry overview ──────
ax = axes[0]
ax.plot(vx_closed, vy_closed, 'k-', linewidth=2, label='Hexagon (six-step boundary)')
ax.plot(cix, ciy, 'royalblue', linestyle='--', linewidth=1.5, label=f'Inscribed circle (m=1.0)')
# Target circle
tx = R_target * np.cos(theta_circle)
ty = R_target * np.sin(theta_circle)
ax.plot(tx, ty, 'darkorange', linestyle=':', linewidth=1.5, label=f'Target circle (m={m_target})')
# Actual trajectory
ax.plot(ax_pts, ay_pts, 'crimson', linewidth=2.5, label='Actual trajectory')

# Mark vertices
ax.scatter(vx, vy, c='k', s=60, zorder=5)
for i, (xv, yv) in enumerate(zip(vx, vy)):
    ax.annotate(f'V{i+1}', (xv, yv), textcoords="offset points", xytext=(5, 8),
                fontsize=10, fontweight='bold', color='black')

ax.set_xlim(-0.85, 0.85)
ax.set_ylim(-0.85, 0.85)
ax.set_aspect('equal')
ax.set_title('Panel 1: Full 360° view', fontweight='bold')
ax.legend(loc='upper right', fontsize=8)
ax.set_xlabel('Vα (× Vdc)')
ax.set_ylabel('Vβ (× Vdc)')
ax.grid(True, alpha=0.3)

# ────── Panel 2: Zoom into one sector (V1 → V2) with construction ──────
ax = axes[1]
# Sector from V1 (30°) to V2 (90°)
theta_sector = np.linspace(np.pi/6, np.pi/2, 200)
hex_sector = np.array([hexagon_radius(t) for t in theta_sector])
actual_sector = np.minimum(R_target, hex_sector)

# Hexagon edge (straight)
hx_s = hex_sector * np.cos(theta_sector)
hy_s = hex_sector * np.sin(theta_sector)

# Target arc
tx_s = R_target * np.cos(theta_sector)
ty_s = R_target * np.sin(theta_sector)

# Actual trajectory
ax_s = actual_sector * np.cos(theta_sector)
ay_s = actual_sector * np.sin(theta_sector)

# Mark intersections
# Find where R_target crosses hex boundary
# Solve: R_target = R_inscribed / cos(θ - θ_mid_of_sector)
# cos(θ - 60°) = R_inscribed / R_target
delta = np.arccos(R_inscribed / R_target)   # half-angle where circle protrudes
# Sector mid-angle = (30° + 90°)/2 = 60°
sector_mid = np.pi / 3  # 60°
theta_A = sector_mid - delta   # intersection near V1 side
theta_B = sector_mid + delta   # intersection near V2 side

# Build piecewise trajectory: hex edge → arc → hex edge
theta_sector_fine = np.linspace(np.pi/6, np.pi/2, 300)
r_sector_fine = np.array([hexagon_radius(t) for t in theta_sector_fine])
actual_fine = np.minimum(R_target, r_sector_fine)

ax_s_fine = actual_fine * np.cos(theta_sector_fine)
ay_s_fine = actual_fine * np.sin(theta_sector_fine)

ax.plot(hx_s, hy_s, 'gray', linewidth=1.2, alpha=0.6, label='Hexagon edge (boundary)')
ax.plot(tx_s, ty_s, 'darkorange', linestyle=':', linewidth=1.5, label='Target circle (overscale)')
ax.plot(ax_s_fine, ay_s_fine, 'crimson', linewidth=3, label='Actual trajectory')

# Shade the "clipped" region
t_clip = np.linspace(theta_A, theta_B, 100)
# Fill between hex edge and target circle (the clipped region)
ax_t = np.linspace(theta_A, theta_B, 60)
ax.fill_betweenx(
    R_target * np.sin(ax_t),
    R_target * np.cos(ax_t),
    hexagon_radius(ax_t) * np.cos(ax_t),
    where=(hexagon_radius(ax_t) > R_target),
    alpha=0.3, color='gold', label=None
)

# Actually let me just shade the "beyond" region simply
clip_x = R_target * np.cos(t_clip)
clip_y = R_target * np.sin(t_clip)
hex_clip_x = np.array([hexagon_radius(t) for t in t_clip]) * np.cos(t_clip)
hex_clip_y = np.array([hexagon_radius(t) for t in t_clip]) * np.sin(t_clip)
ax.fill(np.append(clip_x, hex_clip_x[::-1]),
        np.append(clip_y, hex_clip_y[::-1]),
        alpha=0.25, color='gold', label='Clipped region (target > boundary)')

# Mark intersections
xA, yA = R_target * np.cos(theta_A), R_target * np.sin(theta_A)
xB, yB = R_target * np.cos(theta_B), R_target * np.sin(theta_B)
ax.scatter([xA, xB], [yA, yB], c='crimson', s=80, zorder=7, marker='D',
           edgecolors='darkred', linewidths=1.2)
ax.annotate('A (enter hex edge)', (xA, yA), textcoords="offset points",
            xytext=(-25, 15), fontsize=9, color='darkred',
            arrowprops=dict(arrowstyle='->', color='darkred'))
ax.annotate('B (re-enter circle)', (xB, yB), textcoords="offset points",
            xytext=(10, 20), fontsize=9, color='darkred',
            arrowprops=dict(arrowstyle='->', color='darkred'))

# Labels
ax.annotate('ARC\n(circle segment)', (R_target*0.92*np.cos(sector_mid), R_target*0.92*np.sin(sector_mid)),
            fontsize=10, color='darkorange', ha='center', fontweight='bold')
ax.annotate('STRAIGHT\n(hex edge)', (0.625*np.cos(np.pi/6+0.08), 0.625*np.sin(np.pi/6+0.08)),
            fontsize=10, color='crimson', ha='center', fontweight='bold')
ax.annotate('V₁', (vx[0], vy[0]), fontsize=11, fontweight='bold')
ax.annotate('V₂', (vx[1], vy[1]), fontsize=11, fontweight='bold')

ax.set_xlim(0.05, 0.80)
ax.set_ylim(0.15, 0.80)
ax.set_aspect('equal')
ax.set_title('Panel 2: Single sector (V₁→V₂) detail', fontweight='bold')
ax.set_xlabel('Vα (× Vdc)')
ax.set_ylabel('Vβ (× Vdc)')
ax.legend(loc='lower left', fontsize=8)
ax.grid(True, alpha=0.3)

# ────── Panel 3: R vs θ polar (flat view, 0-360) ──────
ax = axes[2]
theta_deg = np.linspace(0, 360, 720)
theta_rad = np.deg2rad(theta_deg)
hex_all = np.array([hexagon_radius(t) for t in theta_rad])
actual_all = np.minimum(R_target, hex_all)

# Mark zones
in_linear = actual_all < hex_all - 0.001
in_boundary = actual_all >= hex_all - 0.001

ax.fill_between(theta_deg, 0, actual_all, alpha=0.15, color='royalblue')
ax.plot(theta_deg, [R_inscribed]*len(theta_deg), 'royalblue', linestyle='--', linewidth=1.5, label='Inscribed circle (m=1.0)')
ax.plot(theta_deg, hex_all, 'k-', linewidth=1.8, label='Hexagon boundary')
ax.plot(theta_deg, actual_all, 'crimson', linewidth=2.5, label='Actual trajectory')
ax.axhline(R_target, color='darkorange', linestyle=':', linewidth=1.5, label=f'Target radius (m={m_target})')

# Shade boundary-clamped zones
ax.fill_between(theta_deg, R_target, hex_all, where=(R_target > hex_all),
                alpha=0.35, color='gold', label='Clipped → straight edges')

# Mark where transitions happen
for ta in [theta_A, theta_B,
           theta_A+np.pi/3, theta_B+np.pi/3,
           theta_A+2*np.pi/3, theta_B+2*np.pi/3,
           theta_A+np.pi, theta_B+np.pi,
           theta_A+4*np.pi/3, theta_B+4*np.pi/3,
           theta_A+5*np.pi/3, theta_B+5*np.pi/3]:
    ta_deg = np.rad2deg(ta % (2*np.pi))
    ax.axvline(ta_deg, color='crimson', linewidth=0.6, alpha=0.4, linestyle='-')

ax.set_xlim(0, 360)
ax.set_ylim(0.50, 0.72)
ax.set_xlabel('Electrical angle θ (degrees)')
ax.set_ylabel('|V| / Vdc')
ax.set_title('Panel 3: |V| vs angle — arc/edge transitions', fontweight='bold')
ax.legend(loc='lower right', fontsize=8)
ax.grid(True, alpha=0.3)

# Annotation arrows
mid = np.pi/3  # 60°
ax.annotate('', xy=(60, R_inscribed), xytext=(60, R_target),
            arrowprops=dict(arrowstyle='<->', color='darkorange', lw=1.5))
ax.text(68, (R_inscribed+R_target)/2, 'overscale', fontsize=9, color='darkorange', va='center')

# Label "arc" and "straight" on the flat view
arc_mid = np.rad2deg(theta_A + delta/2)
straight_mid = np.rad2deg(theta_A - (theta_A - np.pi/6)/2)
ax.annotate('ARC', xy=(arc_mid, R_target+0.003), fontsize=9, color='darkorange', ha='center')
ax.annotate('ARC', xy=(arc_mid+60, R_target+0.003), fontsize=9, color='darkorange', ha='center')
ax.annotate('STRAIGHT', xy=(straight_mid, 0.655), fontsize=9, color='darkred', ha='center')
ax.annotate('STRAIGHT', xy=(straight_mid+60, 0.655), fontsize=9, color='darkred', ha='center')

plt.tight_layout()
plt.savefig('d:/code/hpm_mctrl/overmodulation_I_trajectory.png', dpi=180, bbox_inches='tight')
print("Saved to overmodulation_I_trajectory.png")
plt.show()
