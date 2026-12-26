# -*- coding: utf-8 -*-
"""SPG 炮弹来向估算：记录敌方火炮炮弹的发射点，换算成小地图格子。

数据来源（均为客户端已有的服务端回调）：
  PlayerAvatar.showTracer(shooterID, shotID, isRicochet, effectsIndex, prefabEffIndex,
                          shellTypeIdx, shellCaliber, refStartPoint, velocity, gravity,
                          maxShotDist, gunIndex, gunInstallationIndex)
      → 火炮炮弹的 tracer 数据；非火炮的 showTracer 不再处理
  PlayerAvatar.explodeProjectile(shotID, ...)
      → 清理已结束弹道的缓存，并在需要时兜底记录发射点格子
  ClientArena.updateVehiclesPosition 不再挂接；普通坦克的 tracer / 最后位置
  兜底 / 受击格子提示已移除，只保留火炮来向。

用发射点换算小地图格子（minimap_utils.getCellIdFromPosition + getCellName），
得到如 'G7' 的格子名。

只报格子，不报精确坐标。
"""
import BigWorld
from Avatar import PlayerAvatar

from gui.mods.elk_rda import core

# shotID -> {'start': Vector3, 'attacker': id}
_tracers = {}
# 最近一次配对成功的 (attackerID -> 格子名)，仅记录火炮
_dir_by_attacker = {}
_arena_uid = [None]

_max_tracers = 64
_old_show_tracer = None
_old_explode = None
_installed = False


# 小地图网格格数兜底值：游戏 2.4.x 的 _DEFUALT_MINIMAP_DIMENSION / _CLASSIC_MINIMAP_DIMENSIONS 均为 10
# （10×10 网格，行字母 A-K 跳过 I）；只有读不到游戏常量时才用它
_MINIMAP_DIMENSION_FALLBACK = 10
_dimension_cache = [0]
# 每场只打一条 SPGDIR-BB 包围盒对照日志
_bbox_logged_arena = [None]


def _minimap_dimensions():
    """小地图网格格数：优先读游戏小地图组件里的常量，取不到再用兜底值。"""
    if _dimension_cache[0] > 0:
        return _dimension_cache[0]
    value = 0
    try:
        from gui.Scaleform.daapi.view.battle.shared.minimap import component as minimap_component
        value = int(getattr(minimap_component, '_DEFUALT_MINIMAP_DIMENSION', 0) or 0)
    except Exception:
        value = 0
    if value <= 0:
        try:
            from gui.Scaleform.daapi.view.battle.classic import minimap as classic_minimap
            value = int(getattr(classic_minimap, '_CLASSIC_MINIMAP_DIMENSIONS', 0) or 0)
        except Exception:
            value = 0
    if value <= 0:
        value = _MINIMAP_DIMENSION_FALLBACK
    _dimension_cache[0] = value
    return value


def _minimap_bbox(arena):
    """小地图包围盒：与游戏小地图一致取 arena.arenaType.boundingBox
    （等价于 arenaVisitor.type.getBoundingBox()）；
    取不到时退回 arena.getSpaceBB()（spaceBoundingBox，四周各外扩 100m，仅兜底）。
    返回 (bbox, 来源名)。"""
    try:
        bbox = arena.arenaType.boundingBox
        if bbox is not None and len(bbox) == 2 and bbox[0] is not None and bbox[1] is not None:
            return bbox, 'arenaType.boundingBox'
    except Exception:
        pass
    try:
        bbox = arena.getSpaceBB()
        if bbox is not None and len(bbox) == 2 and bbox[0] is not None and bbox[1] is not None:
            return bbox, 'arena.getSpaceBB'
    except Exception:
        pass
    return None, 'none'


def _fmt_bbox(bbox):
    try:
        return u'(%.1f,%.1f)-(%.1f,%.1f)' % (bbox[0][0], bbox[0][1], bbox[1][0], bbox[1][1])
    except Exception:
        return u'None'


def _log_bbox_once(arena, bbox, source):
    """每场打一条 SPGDIR-BB 对照日志：arenaType.boundingBox vs arena.getSpaceBB"""
    try:
        uid = arena.arenaUniqueID
    except Exception:
        uid = None
    if uid is not None and _bbox_logged_arena[0] == uid:
        return
    _bbox_logged_arena[0] = uid
    try:
        space_bb = arena.getSpaceBB()
    except Exception:
        space_bb = None
    core.log('SPGDIR-BB', u'dimensions=%s source=%s bbox=%s spaceBB=%s'
             % (_minimap_dimensions(), source, _fmt_bbox(bbox), _fmt_bbox(space_bb)))


def _cell_name(point):
    """World position -> minimap cell name like 'G7' (None if unavailable)."""
    try:
        from gui.battle_control import minimap_utils
        arena = BigWorld.player().arena
        bbox, bbox_source = _minimap_bbox(arena)
        if bbox is None:
            core.log('SPGDIR', u'cell convert failed: bbox unavailable')
            return None
        dimensions = _minimap_dimensions()
        _log_bbox_once(arena, bbox, bbox_source)
        try:
            cellId = minimap_utils.getCellIdFromPosition(point, bbox, dimensions)
            return minimap_utils.getCellName(cellId, dimensions)
        except Exception as e:
            core.log('SPGDIR', u'cell convert failed: %r' % (e,))
            return None
    except Exception as e:
        core.log('SPGDIR', u'cell name failed: %r' % (e,))
        return None


def _point_xyz(point):
    """Vector3 / 3 元组 -> (x, y, z)；取不到返回 None。"""
    if point is None:
        return None
    try:
        return float(point.x), float(point.y), float(point.z)
    except Exception:
        pass
    try:
        return float(point[0]), float(point[1]), float(point[2])
    except Exception:
        return None


class _WorldPoint(object):
    __slots__ = ('x', 'y', 'z')

    def __init__(self, x, y, z):
        self.x = x
        self.y = y
        self.z = z


# 火炮（SPG）的 tracer 起点是游戏沿弹道随机取的一个点（官方 1.13 起，距火炮至少 10m），
# 不是火炮真实位置。用 showTracer 给的 (起点, 速度, 重力) 沿抛物线向回外推、直到落到地形，
# 就能还原发射点所在位置；它只跟火炮自身位置和弹道有关，不随目标（玩家）移动而改变。
_BACKTRACE_STEP = 0.2        # 向回外推的步长（秒）
_BACKTRACE_MAX_TIME = 40.0   # 最多向回外推多久（秒）
_BACKTRACE_FLOOR_Y = -100.0  # 低于这个高度就不再找了
_BACKTRACE_BISECT = 10       # 触地后再二分几次细化位置


def _terrain_height(x, z):
    """(x, z) 处地形表面高度（与游戏 minimap/markers 插件同款查询）；取不到返回 None。"""
    try:
        from Math import Vector3
        player = BigWorld.player()
        if player is None:
            return None
        space_id = player.spaceID
        if space_id is None:
            return None
        hit = BigWorld.wg_collideSegment(space_id,
                                         Vector3(x, 1000.0, z),
                                         Vector3(x, -1000.0, z), 128)
        if hit is None:
            return None
        closest = getattr(hit, 'closestPoint', None)
        if closest is None:
            return None
        return float(closest.y)
    except Exception:
        return None


def _trace_back_origin(point, velocity, gravity):
    """沿抛物线反向外推，返回首个碰到地形的点（_WorldPoint）；失败返回 None。
    抛物线：p(t) = point + velocity * t + 0.5 * (0, -gravity, 0) * t^2，t 为负即向发射点回推。"""
    try:
        g = float(gravity)
    except Exception:
        return None
    if g <= 0.0:
        return None
    p = _point_xyz(point)
    v = _point_xyz(velocity)
    if p is None or v is None:
        return None
    px, py, pz = p
    vx, vy, vz = v
    try:
        import math
        disc = vy * vy + 2.0 * g * (py - _BACKTRACE_FLOOR_Y)
        if disc < 0.0:
            disc = 0.0
        max_time = (-vy + math.sqrt(disc)) / g
    except Exception:
        return None
    if max_time <= 0.0:
        return None
    if max_time > _BACKTRACE_MAX_TIME:
        max_time = _BACKTRACE_MAX_TIME
    prev = None
    ty0 = _terrain_height(px, pz)
    if ty0 is not None and py > ty0:
        prev = 0.0
    step = _BACKTRACE_STEP
    s = 0.0
    hit_s = None
    while s < max_time:
        s += step
        x = px - vx * s
        y = py - vy * s - 0.5 * g * s * s
        z = pz - vz * s
        ty = _terrain_height(x, z)
        if ty is None:
            prev = None
            if y < _BACKTRACE_FLOOR_Y:
                break
            continue
        if y <= ty:
            hit_s = s
            if prev is not None:
                lo, hi = prev, s
                for _ in range(_BACKTRACE_BISECT):
                    mid = (lo + hi) * 0.5
                    mx = px - vx * mid
                    my = py - vy * mid - 0.5 * g * mid * mid
                    mz = pz - vz * mid
                    mty = _terrain_height(mx, mz)
                    if mty is not None and my > mty:
                        lo = mid
                    else:
                        hi = mid
                hit_s = (lo + hi) * 0.5
            break
        prev = s
        if y < _BACKTRACE_FLOOR_Y:
            break
    if hit_s is None:
        return None
    hx = px - vx * hit_s
    hy = py - vy * hit_s - 0.5 * g * hit_s * hit_s
    hz = pz - vz * hit_s
    return _WorldPoint(hx, hy, hz)


def _known_vehicle_position(vehicleID):
    """客户端当前已知的该车真实位置（点亮/在 AoI 内时才有）；取不到返回 None。"""
    if vehicleID is None:
        return None
    try:
        entity = BigWorld.entity(vehicleID)
        if entity is not None:
            xyz = _point_xyz(getattr(entity, 'position', None))
            if xyz is not None and (abs(xyz[0]) > 0.001 or abs(xyz[2]) > 0.001):
                return _WorldPoint(xyz[0], xyz[1], xyz[2])
    except Exception:
        pass
    try:
        arena = BigWorld.player().arena
        positions = getattr(arena, 'positions', None)
        if positions is not None:
            pos = positions.get(vehicleID)
            if pos is not None:
                # ClientArena.__setVehiclePosition 存的是 (x, 0, z)
                if len(pos) >= 3:
                    x, z = float(pos[0]), float(pos[2])
                else:
                    x, z = float(pos[0]), float(pos[1])
                if abs(x) > 0.001 or abs(z) > 0.001:
                    return _WorldPoint(x, 0.0, z)
    except Exception:
        pass
    return None


def _clear_if_arena_changed(arena):
    try:
        uid = arena.arenaUniqueID
    except Exception:
        return
    if uid != _arena_uid[0]:
        _arena_uid[0] = uid
        _dir_by_attacker.clear()
        _tracers.clear()


def _origin_cell(shooterID, point, velocity, gravity):
    """火炮炮弹发射点所在格子，返回 (格子名, 来源)。
    优先用已知车辆真实位置，否则沿弹道反推到地面（tracer 起点是玩家侧随机取的）。"""
    try:
        known = _known_vehicle_position(shooterID)
        if known is not None:
            cell = _cell_name(known)
            if cell:
                return cell, 'vehicle'
    except Exception:
        pass
    try:
        origin = _trace_back_origin(point, velocity, gravity)
        if origin is not None:
            cell = _cell_name(origin)
            if cell:
                return cell, 'spg-backtrace'
    except Exception:
        core.log_exc('SPGDIR-BACKTRACE')
    return _cell_name(point), 'tracer'


def _new_show_tracer(self, shooterID, shotID, isRicochet, effectsIndex, prefabEffIndex,
                      shellTypeIdx, shellCaliber, refStartPoint, velocity, gravity,
                      maxShotDist, gunIndex, gunInstallationIndex):
    global _old_show_tracer
    try:
        try:
            _clear_if_arena_changed(BigWorld.player().arena)
        except Exception:
            pass
        # 普通坦克不做发射点记录；只处理火炮。
        if shooterID and refStartPoint is not None and isSPG(shooterID):
            cell, source = _origin_cell(shooterID, refStartPoint, velocity, gravity)
            _tracers[shotID] = {'start': refStartPoint, 'attacker': shooterID, 'cell': cell}
            # 立刻算出发射点格子并按射手缓存。
            # SPG 炮弹走 ProjectileMover 的 artilleryID(salvo) 分支，不会触发
            # explodeProjectile，所以不能只靠"起落点配对"来触发记录。
            if cell:
                _dir_by_attacker[shooterID] = cell
                raw_cell = _cell_name(refStartPoint)
                core.log('SPGDIR', u'spg shot=%s attacker=%s src=%s raw=%s cell=%s'
                         % (shotID, shooterID, source, raw_cell, cell))
            else:
                core.log('SPGDIR', u'tracer shot=%s attacker=%s cell=None' % (shotID, shooterID))
            if len(_tracers) > _max_tracers:
                # drop oldest
                for k in list(_tracers.keys())[:len(_tracers) - _max_tracers]:
                    _tracers.pop(k, None)
    except Exception:
        core.log_exc('SPGDIR-TRACER')
    return _old_show_tracer(self, shooterID, shotID, isRicochet, effectsIndex, prefabEffIndex,
                             shellTypeIdx, shellCaliber, refStartPoint, velocity, gravity,
                             maxShotDist, gunIndex, gunInstallationIndex)


def _new_explode_projectile(self, shotID, effectsIndex, prefabEffIndex, effectMaterialIndex,
                             shellTypeIdx, shellCaliber, endPoint, velocityDir, speed,
                             damagedDestructibles):
    global _old_explode
    try:
        entry = _tracers.pop(shotID, None)
        if entry is not None:
            name = entry.get('cell')
            if not name:
                name = _cell_name(entry['start'])
            if name:
                _dir_by_attacker[entry['attacker']] = name
            core.log('SPGDIR', u'shot %s attacker %s dir %s'
                     % (shotID, entry['attacker'], name))
    except Exception:
        core.log_exc('SPGDIR-EXPLODE')
    return _old_explode(self, shotID, effectsIndex, prefabEffIndex, effectMaterialIndex,
                        shellTypeIdx, shellCaliber, endPoint, velocityDir, speed,
                        damagedDestructibles)


def getDirectionCell(attackerID):
    """火炮来向格子名，没有记录返回 None。"""
    try:
        try:
            _clear_if_arena_changed(BigWorld.player().arena)
        except Exception:
            pass
        cell = _dir_by_attacker.get(attackerID)
        if cell is None and attackerID is not None:
            # key type may differ (int vs long) - try int form
            try:
                cell = _dir_by_attacker.get(int(attackerID))
            except Exception:
                cell = None
        return cell
    except Exception:
        return None


def isSPG(vehicleID):
    """该车是否为敌方火炮（SPG）。"""
    try:
        arena = BigWorld.player().arena
        av = arena.vehicles.get(vehicleID)
        if av is None:
            return False
        return 'SPG' in av['vehicleType'].type.tags
    except Exception:
        return False


def install():
    global _old_show_tracer, _old_explode, _installed
    if _installed:
        return
    try:
        _old_show_tracer = PlayerAvatar.showTracer
        _old_explode = PlayerAvatar.explodeProjectile
        PlayerAvatar.showTracer = _new_show_tracer
        PlayerAvatar.explodeProjectile = _new_explode_projectile
        _installed = True
        core.log('SPGDIR', u'tracer hooks installed')
    except Exception:
        core.log_exc('SPGDIR-INSTALL')
