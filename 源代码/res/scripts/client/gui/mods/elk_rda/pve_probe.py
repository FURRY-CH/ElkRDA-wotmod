# -*- coding: utf-8 -*-
"""临时 PVE 诊断日志：探测方尖碑信息组件、地图刷新点、紫线(LSBeamTargetComponent)坐标。

只写 ElkRDA.log，不改任何战斗提示/广播行为；不依赖 PVE 专用脚本导入。
"""
import BigWorld
from gui.mods.elk_rda import core

try:
    from gui.mods.elk_rda import spg_direction
except Exception:
    spg_direction = None

_TICK_SECONDS = 1.0
_installed = [False]
_timer = [None]
_arena_uid = [None]
_logged = set()
_seen_comp_names = set()
_last_obelisk_state = [None]
_attached_comp_id = [None]


def _safe_str(value):
    try:
        if isinstance(value, unicode):
            return value
        return unicode(value)
    except Exception:
        try:
            return repr(value)
        except Exception:
            return u'?'


def _iter_items(obj):
    """兼容 dict / BigWorld mapping / list，返回 [(key, value)] 快照。"""
    try:
        if obj is None:
            return []
        if hasattr(obj, 'items'):
            return list(obj.items())
        return list(enumerate(obj))
    except Exception:
        return []


def _point_xyz(point):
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


def _fmt_point(point):
    xyz = _point_xyz(point)
    if xyz is None:
        return u'None'
    return u'(%.2f,%.2f,%.2f)' % xyz


def _cell_of(point):
    """用模组自己的格子换算函数验证坐标是否落在合理格子。"""
    if spg_direction is None or point is None:
        return None
    try:
        return spg_direction._cell_name(point)
    except Exception:
        return None


def _once(uid, key, message):
    sig = (uid, key)
    if sig in _logged:
        return False
    _logged.add(sig)
    core.log('PVE-DIAG', message)
    return True


def _get_vehicle_type_name(arena, vehicleID):
    try:
        info = arena.vehicles.get(vehicleID)
        if not info:
            return None
        vtype = info.get('vehicleType')
        if vtype is None:
            return None
        return getattr(getattr(vtype, 'type', None), 'name', None)
    except Exception:
        return None


def _get_vehicle_extra_tags(arena, vehicleID):
    try:
        info = arena.vehicles.get(vehicleID)
        if not info:
            return None
        vtype = info.get('vehicleType')
        if vtype is None:
            return None
        typ = getattr(vtype, 'type', None)
        tags = getattr(typ, 'tags', None)
        if tags:
            return u','.join(_safe_str(t) for t in tags)
        return None
    except Exception:
        return None


def _hook_obelisk_events(uid, comp):
    """给 LSObeliskInfoComponent 的事件挂日志；对象只挂一次。"""
    try:
        if comp is None:
            return
        cid = id(comp)
        if _attached_comp_id[0] == (uid, cid):
            return
        _attached_comp_id[0] = (uid, cid)
        try:
            comp.onStateChange += _on_obelisk_state
        except Exception:
            pass
        try:
            comp.onObeliskObserved += _on_obelisk_observed
        except Exception:
            pass
    except Exception:
        pass


def _on_obelisk_state(state):
    try:
        core.log('PVE-DIAG', u'OBELISK-EVENT state=%s uid=%s'
                 % (_safe_str(state), _safe_str(_arena_uid[0])))
    except Exception:
        pass


def _on_obelisk_observed(cd):
    try:
        core.log('PVE-DIAG', u'OBELISK-EVENT observedCD=%s uid=%s'
                 % (_safe_str(cd), _safe_str(_arena_uid[0])))
    except Exception:
        pass


def _param_get(param, key, default=None):
    try:
        return param.get(key, default)
    except Exception:
        return default


def _beam_source_id(param):
    return _param_get(param, 'sourceVehicleID')


def _beam_source_pos_text(param):
    return _fmt_point(_param_get(param, 'sourcePosition'))


def _beam_names(param):
    return (_safe_str(_param_get(param, 'beamName')),
            _safe_str(_param_get(param, 'dmgBeamName')))


def _format_beam_param(param):
    """把 beamParams 的一项转成单行文本。"""
    if param is None:
        return u'param=None'
    try:
        getter = param.get
    except Exception:
        getter = None
    if getter is None:
        return _safe_str(param)
    beam_name = _safe_str(getter('beamName', None))
    dmg_name = _safe_str(getter('dmgBeamName', None))
    source_vid = _safe_str(getter('sourceVehicleID', None))
    source_pos = getter('sourcePosition', None)
    src_xyz = _point_xyz(source_pos)
    if src_xyz is None:
        pos_text = u'None'
        cell_text = u'None'
    else:
        pos_text = u'(%.2f,%.2f,%.2f)' % src_xyz
        cell = _cell_of(source_pos)
        cell_text = _safe_str(cell) if cell else u'None'
    try:
        veh_ids = u','.join(_safe_str(x) for x in (getter('vehIDs', ()) or ()))
    except Exception:
        veh_ids = u'?'
    try:
        ent_ids = u','.join(_safe_str(x) for x in (getter('entIDs', ()) or ()))
    except Exception:
        ent_ids = u'?'
    return (u'beam=%s dmg=%s sourceVeh=%s sourcePos=%s cell=%s targetVehs=[%s] targetEnts=[%s]'
            % (beam_name, dmg_name, source_vid, pos_text, cell_text, veh_ids, ent_ids))


def _scan_udos(uid, arena):
    """扫描 BigWorld.userDataObjects，重点记录 obelisk_spawn_*。"""
    udos = getattr(BigWorld, 'userDataObjects', None)
    if udos is None:
        return 0, 0
    total = 0
    pve_total = 0
    for guid, udo in _iter_items(udos):
        total += 1
        try:
            cls_name = type(udo).__name__
        except Exception:
            cls_name = u'?'
        try:
            name = getattr(udo, 'name', None)
        except Exception:
            name = None
        if name is None:
            try:
                name = getattr(udo, 'userDataObjectName', None)
            except Exception:
                pass
        name_text = _safe_str(name) if name is not None else u''
        is_pve_spawn = (cls_name == 'PVESpawnPoint')
        is_obelisk = ('obelisk' in name_text.lower()) or ('obelisk' in cls_name.lower())
        if is_pve_spawn:
            pve_total += 1
        if not is_pve_spawn and not is_obelisk:
            continue
        if is_pve_spawn and not is_obelisk:
            # PVESpawnPoint 很多（小怪点等），只汇总数量，避免刷日志
            continue
        pos = None
        try:
            pos = getattr(udo, 'position', None)
        except Exception:
            pass
        cell = _cell_of(pos) if pos is not None else None
        _once(uid, ('udo', _safe_str(guid), name_text),
              u'UDO guid=%s cls=%s name=%s pos=%s cell=%s'
              % (_safe_str(guid), _safe_str(cls_name), name_text,
                 _fmt_point(pos), _safe_str(cell) if cell else u'None'))
    return total, pve_total


def _scan_arena_vehicles(uid, arena):
    """记录 arena.vehicles 中名称带 Obelisk 的条目，并检查对应实体是否已存在。"""
    vehicles = getattr(arena, 'vehicles', None)
    for vid, info in _iter_items(vehicles):
        vtype_name = _get_vehicle_type_name(arena, vid)
        if not vtype_name or 'obelisk' not in _safe_str(vtype_name).lower():
            continue
        try:
            ent = BigWorld.entity(vid)
        except Exception:
            ent = None
        pos = getattr(ent, 'position', None) if ent is not None else None
        tags = _get_vehicle_extra_tags(arena, vid)
        _once(uid, ('arenaob', _safe_str(vid), ent is not None, _fmt_point(pos)),
              u'ARENA-VEH veh=%s vtype=%s tags=%s entity=%s pos=%s cell=%s'
              % (_safe_str(vid), _safe_str(vtype_name), _safe_str(tags),
                 u'yes' if ent is not None else u'no',
                 _fmt_point(pos), _safe_str(_cell_of(pos)) if pos is not None else u'None'))


def _scan_entities(uid, arena):
    """扫描实体动态组件，重点记录 LSBeamTargetComponent.beamParams。"""
    entities = getattr(BigWorld, 'entities', None)
    if entities is None:
        return False
    found_beam = False
    for eid, ent in _iter_items(entities):
        try:
            eid = getattr(ent, 'id', eid)
        except Exception:
            pass
        vtype_name = _get_vehicle_type_name(arena, eid)
        try:
            pos = getattr(ent, 'position', None)
        except Exception:
            pos = None
        # 实体的动态组件：优先读 dynamicComponents（游戏脚本即这样访问）
        try:
            dyn = getattr(ent, 'dynamicComponents', None)
        except Exception:
            dyn = None
        comp_items = _iter_items(dyn)
        for cname, comp in comp_items:
            try:
                cname_text = _safe_str(cname)
            except Exception:
                cname_text = u'?'
            try:
                cls_name = type(comp).__name__
            except Exception:
                cls_name = u'?'
            low = (cname_text + u' ' + _safe_str(cls_name)).lower()
            try:
                has_beam_params = hasattr(comp, 'beamParams')
            except Exception:
                has_beam_params = False
            is_relevant = has_beam_params or ('beam' in low) or ('obelisk' in low)
            if not is_relevant:
                # 仍记录组件名集合（每场每种只记一次），方便确认 PVE 组件是否同步
                comp_sig = ('compname', _safe_str(cls_name))
                if comp_sig not in _seen_comp_names:
                    _seen_comp_names.add(comp_sig)
                    core.log('PVE-DIAG',
                             u'COMP ent=%s vtype=%s compKey=%s cls=%s'
                             % (_safe_str(eid), _safe_str(vtype_name),
                                cname_text, _safe_str(cls_name)))
                continue
            comp_sig = ('comp', cname_text, _safe_str(cls_name))
            if comp_sig not in _seen_comp_names:
                _seen_comp_names.add(comp_sig)
                core.log('PVE-DIAG',
                         u'COMP ent=%s vtype=%s compKey=%s cls=%s entPos=%s'
                         % (_safe_str(eid), _safe_str(vtype_name),
                            cname_text, _safe_str(cls_name), _fmt_point(pos)))
            beam_params = None
            if has_beam_params:
                try:
                    beam_params = comp.beamParams
                except Exception:
                    beam_params = None
            if beam_params is None:
                continue
            found_beam = True
            try:
                params = list(beam_params)
            except Exception:
                params = [beam_params]
            for idx, param in enumerate(params):
                text = _format_beam_param(param)
                # 同一方尖碑会被多个小怪连线；按坐标/来源去重，避免刷大量重复行
                beam_key = ('beam', _safe_str(_beam_source_id(param)),
                            _beam_source_pos_text(param), _beam_names(param))
                _once(uid, beam_key,
                      u'BEAM ent=%s vtype=%s comp=%s %s'
                      % (_safe_str(eid), _safe_str(vtype_name), cname_text, text))
        # 有些组件对象可能没有放在 dynamicComponents 里，兜底尝试直接属性
        try:
            direct = getattr(ent, 'LSBeamTargetComponent', None)
        except Exception:
            direct = None
        if direct is not None and not comp_items:
            try:
                beam_params = getattr(direct, 'beamParams', None)
                if beam_params is not None:
                    found_beam = True
                    try:
                        params = list(beam_params)
                    except Exception:
                        params = [beam_params]
                    for idx, param in enumerate(params):
                        text = _format_beam_param(param)
                        beam_key = ('beam-direct', _safe_str(_beam_source_id(param)),
                                    _beam_source_pos_text(param), _beam_names(param))
                        _once(uid, beam_key,
                              u'BEAM ent=%s vtype=%s comp=direct %s'
                              % (_safe_str(eid), _safe_str(vtype_name), text))
            except Exception:
                pass
        # 单独记录方尖碑本体/带 obelisk 名称的车辆是否出现在实体表
        if vtype_name and 'obelisk' in _safe_str(vtype_name).lower():
            tags = _get_vehicle_extra_tags(arena, eid)
            _once(uid, ('obveh', _safe_str(eid), _fmt_point(pos)),
                  u'OBVEH ent=%s vtype=%s tags=%s pos=%s cell=%s'
                  % (_safe_str(eid), _safe_str(vtype_name), _safe_str(tags),
                     _fmt_point(pos), _safe_str(_cell_of(pos)) if pos is not None else u'None'))
    return found_beam


def _scan():
    _timer[0] = None
    try:
        try:
            BWP = BigWorld.player()
        except Exception:
            BWP = None
        arena = getattr(BWP, 'arena', None) if BWP is not None else None
        if arena is None:
            return
        try:
            uid = arena.arenaUniqueID
        except Exception:
            uid = None
        if uid is None:
            return
        if uid != _arena_uid[0]:
            _arena_uid[0] = uid
            _logged.clear()
            _seen_comp_names.clear()
            _last_obelisk_state[0] = None
            _attached_comp_id[0] = None

        arena_info = getattr(arena, 'arenaInfo', None)
        ob_comp = getattr(arena_info, 'LSObeliskInfoComponent', None) if arena_info is not None else None
        try:
            arena_type_name = getattr(getattr(arena, 'arenaType', None), 'name', None)
        except Exception:
            arena_type_name = None
        total_udo, pve_udo = _scan_udos(uid, arena)
        has_pve_udo = pve_udo > 0
        _scan_arena_vehicles(uid, arena)
        found_beam = _scan_entities(uid, arena)
        is_pve = (ob_comp is not None) or has_pve_udo or found_beam

        if not is_pve:
            return

        _once(uid, ('arena',),
              u'ARENA uid=%s type=%s udos=%d pveSpawnPoints=%d obeliskComp=%s'
              % (_safe_str(uid), _safe_str(arena_type_name), total_udo, pve_udo,
                 u'yes' if ob_comp is not None else u'no'))

        if ob_comp is not None:
            _hook_obelisk_events(uid, ob_comp)
            try:
                is_present = getattr(ob_comp, 'isPresent', None)
            except Exception:
                is_present = None
            try:
                observed_cd = getattr(ob_comp, 'observedObeliskCD', None)
            except Exception:
                observed_cd = None
            state = (_safe_str(is_present), _safe_str(observed_cd))
            if state != _last_obelisk_state[0]:
                _last_obelisk_state[0] = state
                core.log('PVE-DIAG', u'OBELISK-INFO present=%s observedCD=%s'
                         % (state[0], state[1]))
    except Exception:
        core.log_exc('PVE-DIAG-SCAN')
    finally:
        try:
            _timer[0] = BigWorld.callback(_TICK_SECONDS, _scan)
        except Exception:
            _timer[0] = None


def install():
    if _installed[0]:
        return
    _installed[0] = True
    try:
        _timer[0] = BigWorld.callback(_TICK_SECONDS, _scan)
        core.log('PVE-DIAG', u'probe installed')
    except Exception:
        core.log_exc('PVE-DIAG-INSTALL')