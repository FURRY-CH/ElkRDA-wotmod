# -*- coding: utf-8 -*-
import time
import BattleReplay
import BigWorld
from gui.mods.elk_rda import core
from gui.mods.elk_rda import language
from gui.mods.elk_rda import local_hints
from gui.mods.elk_rda import broadcast_simple
from gui.mods.elk_rda import broadcast_outgoing
from gui.mods.elk_rda import broadcast_black_gun

_FIRE_ACCUMULATE_TIMEOUT = 3.0
_fire_cache = {}

_RAM_MERGE_WINDOW = 0.5
_ram_cache = {}

# 所有代表"弹药架殉爆"的死亡分类
_AMMO_RACK_KINDS = frozenset(('ammo_bay_exploded', 'ammo_bay_destroyed', 'turret_detached'))


def _merge_cfg(name):
    # 默认模板按当前语言从 language 模块取（含 format_defender 等主配置未覆盖的字段）
    base = language.get_default_section(name)
    merged = dict(base)
    raw = core.ElkRDA_settings.get(name)
    if isinstance(raw, dict):
        merged.update(raw)
    # 用户清空某文本字段时回退到当前语言默认值
    for k, v in base.iteritems():
        if isinstance(v, basestring) and not merged.get(k):
            merged[k] = v
    return merged


if not hasattr(core, '_last_shot_used'):
    core._last_shot_used = {}


def reset_fire_state():
    for key, entry in list(_fire_cache.items()):
        cb = entry.get('cb')
        if cb is not None:
            try:
                BigWorld.cancelCallback(cb)
            except Exception:
                pass
    _fire_cache.clear()

    for other_id, entry in list(_ram_cache.items()):
        cb = entry.get('cb')
        if cb is not None:
            try:
                BigWorld.cancelCallback(cb)
            except Exception:
                pass
    _ram_cache.clear()


def reset_arena_state():
    """换场时取消所有伤害/连发/受击/出伤回调并清空跨场缓存。"""
    reset_fire_state()
    for key, entry in list(core.burstCache.items()):
        cb = entry[0] if entry else None
        if cb is not None:
            try:
                BigWorld.cancelCallback(cb)
            except Exception:
                pass
    core.burstCache.clear()
    core._last_shot_used.clear()
    local_hints.reset_hint_state()
    broadcast_simple.reset_incoming_state()
    broadcast_outgoing.reset_all()


def _pop_fire_entries_for_defender(defenderID):
    total = 0
    keys_to_remove = []
    for key, entry in _fire_cache.items():
        if key[1] == defenderID:
            cb = entry.get('cb')
            if cb is not None:
                try:
                    BigWorld.cancelCallback(cb)
                except Exception:
                    pass
            total += entry.get('damage', 0)
            keys_to_remove.append(key)
    for k in keys_to_remove:
        del _fire_cache[k]
    return total


def _iter_gun_shots(gun):
    if gun is None:
        return
    try:
        shots = gun.shots
    except Exception:
        return
    for shot in shots:
        yield shot


def _iter_gun_container(container):
    """副炮容器可能是列表，也可能是 name -> GunDescr 的字典"""
    if not container:
        return
    try:
        if isinstance(container, dict):
            for gun in container.values():
                yield gun
        else:
            for gun in container:
                yield gun
    except Exception:
        return


def _iter_vehicle_shots(vtype):
    """遍历主炮与副炮的全部炮弹（副炮描述在 turret.secondaryGuns 里）"""
    # 新版客户端：车辆描述符的 gunInstallations 才是炮位的权威来源
    # （0=主炮，1+=辅助武器/同轴火箭发射器等），turrets 在该版本是 (turret, gun) 元组对
    for slot in getattr(vtype, 'gunInstallations', ()) or ():
        gun = getattr(slot, 'gun', None)
        for shot in _iter_gun_shots(gun):
            yield shot
    try:
        for turret in getattr(vtype, 'turrets', ()) or ():
            for gun in (getattr(turret, 'gun', None),):
                for shot in _iter_gun_shots(gun):
                    yield shot
            for gun in _iter_gun_container(getattr(turret, 'secondaryGuns', None)):
                for shot in _iter_gun_shots(gun):
                    yield shot
    except Exception:
        pass
    for gun in (getattr(vtype, 'gun', None),):
        for shot in _iter_gun_shots(gun):
            yield shot
    for gun in _iter_gun_container(getattr(vtype, 'secondaryGuns', None)):
        for shot in _iter_gun_shots(gun):
            yield shot


def _get_installation_gun(attacker, gunInstallationIndex):
    """按炮位索引取炮描述符；0=主炮，1+=辅助武器/同轴火箭发射器等。
    没有索引或取不到炮位时返回 None（调用方走旧的全局扫描）。"""
    try:
        vtype = attacker['vehicleType']
        if gunInstallationIndex is not None:
            slots = getattr(vtype, 'gunInstallations', None)
            if slots:
                idx = int(gunInstallationIndex)
                if 0 <= idx < len(slots):
                    gun = getattr(slots[idx], 'gun', None)
                    if gun is not None:
                        return gun
        if gunInstallationIndex in (None, 0):
            return getattr(vtype, 'gun', None)
    except Exception:
        pass
    return None


def _is_main_gun_shot(attacker, shotUsed):
    """判断命中的炮弹是否来自主炮（副炮弹道不应参与敌方装填数秒）"""
    if shotUsed is None:
        return True
    try:
        gun = _get_installation_gun(attacker, 0)
        if gun is None:
            gun = getattr(attacker['vehicleType'], 'gun', None)
        for shot in _iter_gun_shots(gun):
            if shot is shotUsed:
                return True
        return False
    except Exception:
        return True


def _is_main_gun_hit(attacker, gunInstallationIndex, shotUsed):
    """本次命中是否来自主炮炮位。

    有 gunInstallationIndex 时以炮位为准（0=主炮，其它=辅助武器/同轴火箭发射器等）；
    没有炮位信息时才退回按 shotUsed 判断。
    """
    if gunInstallationIndex is not None:
        try:
            return int(gunInstallationIndex) == 0
        except Exception:
            pass
    return _is_main_gun_shot(attacker, shotUsed)


def _lookup_shot_used(attacker, effectIndex, gunInstallationIndex=None):
    """按 effectsIndex 找这次命中的炮弹描述。

    带 gunInstallationIndex 时只在对应炮位的炮里找 —— 主炮和辅助武器可能
    使用同一种炮弹（effectsIndex 相同），只按 effectsIndex 会串成另一门炮。
    该炮位里找不到就返回 None，不回退到主炮（宁可不显示，也不能张冠李戴）。
    """
    if attacker is None:
        return None
    try:
        vtype = attacker['vehicleType']
        if vtype is None:
            return None
        gun = _get_installation_gun(attacker, gunInstallationIndex)
        if gun is not None:
            # 主炮保持旧行为：优先用当前装填的弹（vtype.shot）
            try:
                if gun is getattr(vtype, 'gun', None) and getattr(vtype, 'shot', None) is not None:
                    if vtype.shot.shell.effectsIndex == effectIndex:
                        return vtype.shot
            except Exception:
                pass
            for shot in _iter_gun_shots(gun):
                try:
                    if shot.shell.effectsIndex == effectIndex:
                        return shot
                except Exception:
                    pass
            if gunInstallationIndex is not None:
                return None
        if getattr(vtype, 'shot', None) is not None:
            if vtype.shot.shell.effectsIndex == effectIndex:
                return vtype.shot
        for shot in _iter_vehicle_shots(vtype):
            try:
                if shot.shell.effectsIndex == effectIndex:
                    return shot
            except Exception:
                pass
    except Exception:
        pass
    return None


def _resolve_shot_used(attackerID, defenderID, effectIndex=None):
    shotUsed = core._last_shot_used.get(defenderID)
    if shotUsed is not None:
        return shotUsed
    if effectIndex is None:
        return None
    BWP = BigWorld.player()
    attacker = BWP.arena.vehicles.get(attackerID) if attackerID else None
    return _lookup_shot_used(attacker, effectIndex)


def _get_burst_window(attacker, cfg):
    try:
        w = core.getAutocannonWindow(attacker)
        if w is not None:
            return w

        gun = attacker['vehicleType'].gun
        short_delay = None
        if gun.clip[0] > 1:
            short_delay = gun.clip[1]
        elif gun.burst[0] > 1:
            short_delay = gun.burst[1]

        if short_delay is not None and short_delay > 0:
            return float(short_delay) + 0.5
    except Exception:
        pass
    return float(cfg.get('window_seconds', 3))


def _is_spg(attacker):
    # SPG 单发高伤，不存在连发压制，明确排除在连发压缩之外
    try:
        return 'SPG' in attacker['vehicleType'].type.tags
    except Exception:
        return False


def _view_context():
    BWP = BigWorld.player()
    BWPA = BWP.arena
    spectatedID = BWP.inputHandler.ctrl.curVehicleID \
        if core.ElkRDA_settings['spectator'] and not BWP.isVehicleAlive \
        and hasattr(BWP.inputHandler.ctrl, 'curVehicleID') else None
    spectatedIsAlly = False
    if spectatedID is not None and BWPA is not None:
        specVehicle = BWPA.vehicles.get(spectatedID)
        if specVehicle is not None:
            spectatedIsAlly = specVehicle['team'] == BWP.team
    return BWP.playerVehicleID, spectatedID, spectatedIsAlly


# ---------- 特殊死亡 ----------

def handle_special_death(attackerID, defenderID, death_kind, oldHealth, attackReasonID, actual_damage=0):
    if BattleReplay.g_replayCtrl.isPlaying:
        return

    fire_accumulated = _pop_fire_entries_for_defender(defenderID)

    if death_kind == 'kill_skip':
        core.log('KILL-SKIP', u'defender=%s (-3 by shot, fire_acc=%d cleared, no broadcast)'
                 % (defenderID, fire_accumulated))
        return

    _record_taunt_damage(attackerID, defenderID, actual_damage)

    playerVID, spectatedID, spectatedIsAlly = _view_context()
    isSelfAttacker = attackerID == playerVID
    isSelfDefender = defenderID == playerVID
    isSpecAttacker = spectatedID is not None and attackerID == spectatedID and spectatedIsAlly
    isSpecDefender = spectatedID is not None and defenderID == spectatedID and spectatedIsAlly

    if isSelfAttacker or isSpecAttacker:
        prefix = u'' if isSelfAttacker else core._getSpectatorPrefix()
        _dispatch_special_death_attacker(attackerID, defenderID, death_kind, oldHealth,
                                         fire_accumulated, actual_damage, prefix)
        return

    if isSelfDefender or isSpecDefender:
        prefix = u'' if isSelfDefender else core._getSpectatorPrefix()
        _dispatch_special_death_defender(attackerID, defenderID, death_kind, oldHealth,
                                         fire_accumulated, actual_damage, prefix)
        return


def _dispatch_special_death_attacker(attackerID, defenderID, death_kind, oldHealth,
                                     fire_accumulated, actual_damage, prefix):
    # turret_detached 在这里被当作殉爆处理
    if death_kind in _AMMO_RACK_KINDS:
        announce_ammo_rack_explosion(attackerID, defenderID, oldHealth, death_kind, prefix,
                                     view='attacker', actual_damage=actual_damage)
    elif death_kind == 'fuel_exploded':
        announce_fuel_explosion(attackerID, defenderID, oldHealth, fire_accumulated, prefix,
                                view='attacker')
    elif death_kind == 'fall_ramming':
        pass
    else:
        core.log('SPECIAL-DEATH', u'attacker-view unhandled kind=%s defender=%s' % (death_kind, defenderID))


def _dispatch_special_death_defender(attackerID, defenderID, death_kind, oldHealth,
                                     fire_accumulated, actual_damage, prefix):
    # turret_detached 在这里被当作殉爆处理
    if death_kind in _AMMO_RACK_KINDS:
        announce_ammo_rack_explosion(attackerID, defenderID, oldHealth, death_kind, prefix,
                                     view='defender', actual_damage=actual_damage)
    elif death_kind == 'fuel_exploded':
        announce_fuel_explosion(attackerID, defenderID, oldHealth, fire_accumulated, prefix,
                                view='defender')
    elif death_kind == 'fall_ramming':
        announce_fall_death(attackerID, defenderID, oldHealth, prefix)
    else:
        core.log('SPECIAL-DEATH', u'defender-view unhandled kind=%s defender=%s' % (death_kind, defenderID))


def announce_ammo_rack_explosion(attackerID, defenderID, oldHealth, death_kind, prefix=u'',
                                 view='attacker', actual_damage=0):
    cfg = _merge_cfg('announce_ammo_rack')
    if not cfg.get('enabled', True):
        return
    if view == 'defender':
        fmt = cfg.get('format_defender')
    else:
        fmt = cfg.get('format')
    if not fmt:
        return

    shotUsed = _resolve_shot_used(attackerID, defenderID)
    burst_total = 1
    key = '%s#%s' % (defenderID, attackerID)
    if key in core.burstCache:
        burst_total = core.burstCache[key][3]

    real_damage = actual_damage if actual_damage > 0 else oldHealth

    extraSubst = {
        'burst_total': str(burst_total),
        'death_kind': death_kind,
        'view': view,
        'damage': str(real_damage),
    }
    try:
        msg = core.formatMessage(fmt, attackerID, defenderID, real_damage, burst_total, burst_total,
                                 shotUsed, extraSubst=extraSubst)
        core._do_broadcast(prefix + msg, category='ammo_rack')
        core.log('AMMORACK', u'%s view=%s: attacker=%s defender=%s oldHealth=%d actual_damage=%d burst=%d -> broadcast'
                 % (death_kind, view, attackerID, defenderID, oldHealth, real_damage, burst_total))
    except Exception:
        core.log_exc('AMMORACK-FMT')


def announce_fuel_explosion(attackerID, defenderID, oldHealth, fire_accumulated, prefix=u'', view='attacker'):
    cfg = _merge_cfg('announce_fire_damage')
    if not cfg.get('enabled', True):
        return
    if view == 'defender':
        fmt = cfg.get('format_defender')
    else:
        fmt = cfg.get('format')
    if not fmt:
        return

    shotUsed = _resolve_shot_used(attackerID, defenderID)
    total = oldHealth + fire_accumulated

    extraSubst = {
        'damage': str(total),
        'fire_accumulated': str(fire_accumulated),
        'death_kind': 'fuel_exploded',
        'view': view,
    }
    try:
        msg = core.formatMessage(fmt, attackerID, defenderID, total, 1, 1, shotUsed,
                                 extraSubst=extraSubst)
        core._do_broadcast(prefix + msg, category='fire')
        core.log('FIRE', u'fuel_exploded view=%s: attacker=%s defender=%s oldHealth=%d fire_acc=%d total=%d -> broadcast'
                 % (view, attackerID, defenderID, oldHealth, fire_accumulated, total))
    except Exception:
        core.log_exc('FIRE-FMT')


def announce_fall_death(attackerID, defenderID, oldHealth, prefix=u''):
    cfg = _merge_cfg('announce_fall')
    if not cfg.get('enabled', True):
        return
    fmt = cfg.get('format_death')

    extraSubst = {'death_kind': 'fall_ramming', 'damage': str(max(0, oldHealth))}
    try:
        core.log('DIAG-FALL', u'fall_death attacker=%s defender=%s oldHealth=%s fmt=%s'
                 % (attackerID, defenderID, oldHealth, bool(fmt)))
    except Exception:
        pass
    try:
        msg = core.formatMessage(fmt, attackerID, defenderID, oldHealth, 1, 1, None,
                                 extraSubst=extraSubst)
        core._do_broadcast(prefix + msg, category='fall_death')
        core.log('FALL', u'fall_ramming: defender=%s oldHealth=%d -> broadcast'
                 % (defenderID, oldHealth))
    except Exception:
        core.log_exc('FALL-DEATH-FMT')


# ---------- 撞击（双向合并） ----------

def handle_ramming_damage(attackerID, defenderID, damage):
    if BattleReplay.g_replayCtrl.isPlaying:
        return

    _record_taunt_damage(attackerID, defenderID, damage)

    playerVID, spectatedID, spectatedIsAlly = _view_context()
    isSelfDefender = defenderID == playerVID
    isSelfAttacker = attackerID == playerVID
    isSpecDefender = spectatedID is not None and defenderID == spectatedID and spectatedIsAlly
    isSpecAttacker = spectatedID is not None and attackerID == spectatedID and spectatedIsAlly

    if isSelfDefender:
        other_id = attackerID
        my_damage_inc = damage
        other_damage_inc = 0
        is_self_view = True
        actor_id = playerVID
    elif isSelfAttacker:
        other_id = defenderID
        my_damage_inc = 0
        other_damage_inc = damage
        is_self_view = True
        actor_id = playerVID
    elif isSpecDefender:
        other_id = attackerID
        my_damage_inc = damage
        other_damage_inc = 0
        is_self_view = False
        actor_id = spectatedID
    elif isSpecAttacker:
        other_id = defenderID
        my_damage_inc = 0
        other_damage_inc = damage
        is_self_view = False
        actor_id = spectatedID
    else:
        return

    entry = _ram_cache.get(other_id)
    if entry is None:
        entry = {
            'my_damage': 0,
            'other_damage': 0,
            'cb': None,
            'is_self_view': is_self_view,
            'actor_id': actor_id,
        }
        _ram_cache[other_id] = entry
    else:
        if entry.get('cb') is not None:
            try:
                BigWorld.cancelCallback(entry['cb'])
            except Exception:
                pass
            entry['cb'] = None

    entry['my_damage'] += my_damage_inc
    entry['other_damage'] += other_damage_inc
    entry['is_self_view'] = is_self_view
    entry['actor_id'] = actor_id

    entry['cb'] = BigWorld.callback(
        _RAM_MERGE_WINDOW,
        lambda oid=other_id: _flush_ramming(oid),
    )


def _flush_ramming(other_id):
    entry = _ram_cache.pop(other_id, None)
    if entry is None:
        return

    cfg = _merge_cfg('announce_ramming')
    if not cfg.get('enabled', True):
        return

    my_damage = entry.get('my_damage', 0)
    other_damage = entry.get('other_damage', 0)
    total = my_damage + other_damage
    if total < int(cfg.get('min_damage', 50)):
        return

    actor_id = entry.get('actor_id')
    is_self_view = entry.get('is_self_view', True)
    prefix = u'' if is_self_view else core._getSpectatorPrefix()

    fmt = cfg.get('format')
    extraSubst = {
        'ram_out_damage': str(other_damage),
        'ram_in_damage': str(my_damage),
        'ram_total_damage': str(total),
    }
    try:
        msg = core.formatMessage(fmt, actor_id, other_id, other_damage, 1, 1, None, extraSubst=extraSubst)
        core._do_broadcast(prefix + msg, category='ramming')
        core.log('RAM', u'merged: actor=%s other=%s out=%d in=%d total=%d -> broadcast'
                 % (actor_id, other_id, other_damage, my_damage, total))
    except Exception:
        core.log_exc('RAM-FMT')


# ---------- 世界碰撞 / 坠落（非致死） ----------

def handle_world_collision_damage(attackerID, defenderID, damage):
    if BattleReplay.g_replayCtrl.isPlaying:
        return

    playerVID, spectatedID, spectatedIsAlly = _view_context()
    isSelfDefender = defenderID == playerVID
    isSpecDefender = spectatedID is not None and defenderID == spectatedID and spectatedIsAlly

    if not (isSelfDefender or isSpecDefender):
        return

    cfg = _merge_cfg('announce_fall')
    if not cfg.get('enabled', True):
        return
    if damage < int(cfg.get('min_damage', 1)):
        return

    fmt = cfg.get('format')
    prefix = u'' if isSelfDefender else core._getSpectatorPrefix()
    try:
        core.log('DIAG-FALL', u'world_collision attacker=%s in_vehicles=%s fmt=%s dmg=%s'
                 % (attackerID, attackerID in BigWorld.player().arena.vehicles, bool(fmt), damage))
    except Exception:
        pass
    try:
        msg = core.formatMessage(fmt, attackerID, defenderID, damage, 1, 1, None)
        core._do_broadcast(prefix + msg, category='fall')
        core.log('FALL', u'world_collision: defender=%s damage=%d -> broadcast'
                 % (defenderID, damage))
    except Exception:
        core.log_exc('FALL-FMT')


# ---------- 起火累积（双向） ----------

def handle_fire_damage(attackerID, defenderID, damage):
    if BattleReplay.g_replayCtrl.isPlaying:
        return
    if damage <= 0:
        return

    _record_taunt_damage(attackerID, defenderID, damage)

    playerVID, spectatedID, spectatedIsAlly = _view_context()
    isSelfAttacker = attackerID == playerVID
    isSelfDefender = defenderID == playerVID
    isSpecAttacker = spectatedID is not None and attackerID == spectatedID and spectatedIsAlly
    isSpecDefender = spectatedID is not None and defenderID == spectatedID and spectatedIsAlly

    if isSelfAttacker:
        view, is_self_view = 'attacker', True
    elif isSelfDefender:
        view, is_self_view = 'defender', True
    elif isSpecAttacker:
        view, is_self_view = 'attacker', False
    elif isSpecDefender:
        view, is_self_view = 'defender', False
    else:
        return

    key = (attackerID, defenderID)
    entry = _fire_cache.get(key)
    if entry is None:
        entry = {
            'damage': 0,
            'shotUsed': core._last_shot_used.get(defenderID),
            'first_time': time.time(),
            'cb': None,
            'view': view,
            'is_self_view': is_self_view,
        }
        _fire_cache[key] = entry
    else:
        if entry.get('cb') is not None:
            try:
                BigWorld.cancelCallback(entry['cb'])
            except Exception:
                pass
            entry['cb'] = None

    entry['damage'] += damage
    entry['cb'] = BigWorld.callback(
        _FIRE_ACCUMULATE_TIMEOUT,
        lambda k=key: _flush_fire_damage(k, reason='timeout'),
    )


def _flush_fire_damage(key, reason='timeout'):
    entry = _fire_cache.pop(key, None)
    if entry is None:
        return

    cfg = _merge_cfg('announce_fire_damage')
    if not cfg.get('enabled', True):
        return
    view = entry.get('view', 'attacker')
    if view == 'defender':
        fmt = cfg.get('format_defender')
    else:
        fmt = cfg.get('format')
    if not fmt:
        return

    total = entry.get('damage', 0)
    if total <= 0:
        return

    attackerID, defenderID = key
    shotUsed = entry.get('shotUsed')
    extraSubst = {
        'damage': str(total),
        'fire_ticks': str(total),
        'reason': reason,
        'view': view,
    }
    try:
        msg = core.formatMessage(fmt, attackerID, defenderID, total, 1, 1, shotUsed,
                                 extraSubst=extraSubst)
        prefix = u'' if entry.get('is_self_view') else core._getSpectatorPrefix()
        core._do_broadcast(prefix + msg, category='fire')
        core.log('FIRE', u'flush (%s) view=%s: attacker=%s defender=%s total=%d -> broadcast'
                 % (reason, view, attackerID, defenderID, total))
    except Exception:
        core.log_exc('FIRE-FLUSH')


# ---------- 伤害分发 ----------

def _record_taunt_damage(attackerID, defenderID, damage):
    """累计己方对敌伤害，供群体嘲讽兜底统计使用。"""
    try:
        if not damage or damage <= 0:
            return
        BWPA = BigWorld.player().arena
        attacker = BWPA.vehicles.get(attackerID) if attackerID else None
        defender = BWPA.vehicles.get(defenderID) if defenderID else None
        if attacker is not None and defender is not None:
            core.record_team_damage(attackerID, attacker.get('team'),
                                    defender.get('team'), damage)
    except Exception:
        core.log_exc('TAUNT-RECORD')


def announce_damage(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed,
                    isSelfAttacker, isSelfDefender, isSpecAttacker, isSpecDefender,
                    gunInstallationIndex=None):

    _record_taunt_damage(attackerID, defenderID, damage)

    local_hints.show_damage_hint(
        attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed,
        isSelfAttacker, isSelfDefender, isSpecDefender,
        gunInstallationIndex=gunInstallationIndex
    )

    if BattleReplay.g_replayCtrl.isPlaying:
        return

    if isSelfDefender:
        broadcast_simple.trigger_incoming(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed)
        broadcast_simple.announce_spg_hit(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed, False)
    elif isSpecDefender:
        broadcast_simple.trigger_incoming(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed, True)
        broadcast_simple.announce_spg_hit(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed, True)


def announce_burst(attackerID, defenderID, shotUsed, gunInstallationIndex=None):
    burstCacheKey = '%s#%s' % (defenderID, attackerID)
    burstCacheTuple = core.burstCache.pop(burstCacheKey, None)
    if burstCacheTuple is None:
        return
    damage = burstCacheTuple[1]
    hits = burstCacheTuple[2]
    total = burstCacheTuple[3]
    BWP = BigWorld.player()
    if BWP is None:
        return
    BWPA = getattr(BWP, 'arena', None)
    if BWPA is None:
        return
    spectatedID = BWP.inputHandler.ctrl.curVehicleID if core.ElkRDA_settings['spectator'] and not BWP.isVehicleAlive and hasattr(BWP.inputHandler.ctrl, 'curVehicleID') else None
    isSelfAttacker = attackerID == BWP.playerVehicleID
    isSelfDefender = defenderID == BWP.playerVehicleID
    isSpecAttacker = spectatedID is not None and attackerID == spectatedID
    isSpecDefender = spectatedID is not None and defenderID == spectatedID
    spectatedIsAlly = False
    if (isSpecAttacker or isSpecDefender) and spectatedID is not None:
        specVehicle = BWPA.vehicles.get(spectatedID)
        if specVehicle is not None:
            spectatedIsAlly = specVehicle['team'] == BWP.team
    attacker = BWPA.vehicles.get(attackerID)

    announce_damage(attackerID, defenderID, damage, hits, total, shotUsed,
                    isSelfAttacker, isSelfDefender, isSpecAttacker, isSpecDefender,
                    gunInstallationIndex=gunInstallationIndex)
    if BattleReplay.g_replayCtrl.isPlaying:
        return
    if isSelfAttacker:
        broadcast_outgoing.handle_outgoing(attackerID, defenderID, damage, shotUsed, attacker, True, False, hits, total)
        broadcast_black_gun.blackgun_on_hit(attackerID, defenderID, damage, shotUsed, True, False, hits, total)
    elif spectatedIsAlly and isSpecAttacker:
        broadcast_outgoing.handle_outgoing(attackerID, defenderID, damage, shotUsed, attacker, False, True, hits, total)
        broadcast_black_gun.blackgun_on_hit(attackerID, defenderID, damage, shotUsed, False, True, hits, total)


def announce_damage_proxy(attackerID, defenderID, damage, effectIndex, is_kill=False,
                          gunInstallationIndex=None):
    if attackerID == 0:
        return
    BWP = BigWorld.player()
    BWPA = BWP.arena
    spectatedID = BWP.inputHandler.ctrl.curVehicleID if core.ElkRDA_settings['spectator'] and not BWP.isVehicleAlive and hasattr(BWP.inputHandler.ctrl, 'curVehicleID') else None
    isSelfAttacker = attackerID == BWP.playerVehicleID
    isSelfDefender = defenderID == BWP.playerVehicleID
    isSpecAttacker = spectatedID is not None and attackerID == spectatedID
    isSpecDefender = spectatedID is not None and defenderID == spectatedID
    spectatedIsAlly = False
    if (isSpecAttacker or isSpecDefender) and spectatedID is not None:
        specVehicle = BWPA.vehicles.get(spectatedID)
        if specVehicle is not None:
            spectatedIsAlly = specVehicle['team'] == BWP.team
    if not (isSelfAttacker or isSelfDefender or (spectatedIsAlly and (isSpecAttacker or isSpecDefender))):
        return

    attacker = BWPA.vehicles.get(attackerID)
    defender = BWPA.vehicles.get(defenderID)
    if attacker is None or attacker['vehicleType'] is None:
        return
    if defender is None or defender['vehicleType'] is None:
        return

    shotUsed = _lookup_shot_used(attacker, effectIndex, gunInstallationIndex)
    if shotUsed is not None:
        shellUsed = shotUsed.shell
        if shellUsed.id not in core.shellImproved:
            core.shellImproved[shellUsed.id] = core.isShellImproved(*shellUsed.id)

    burst_cfg = core.ElkRDA_settings['burst_compression']
    is_autocannon = core.isAutocannonTank(attacker)
    gun = attacker['vehicleType'].gun
    burst0 = gun.burst[0]
    clip0 = gun.clip[0]
    is_burst_gun = (burst0 > 1) or (clip0 > 1)
    enabled = burst_cfg.get('enabled', True) and not _is_spg(attacker)

    # 敌方命中自己：记录两次命中间隔，用于修正敌方装填显示（仅本地提示，且需已启用）。
    # 数秒只对单发炮与 Y 系双管生效；弹匣/连发/弹鼓/传统双管在 record 内部整辆排除；
    # 只看本次命中的炮位（gunInstallationIndex）：0=主炮才计入；
    # 辅助武器/同轴火箭发射器等特殊武器（其他炮位）不计入。
    if (isSelfDefender and damage > 0 and core.isMeasuredReloadEnabled()
            and _is_main_gun_hit(attacker, gunInstallationIndex, shotUsed)):
        core.record_enemy_reload_hit(attackerID)

    if (is_burst_gun or is_autocannon) and enabled:
        burstCacheKey = '%s#%s' % (defenderID, attackerID)
        burstCacheTuple = core.burstCache.get(burstCacheKey)
        if burstCacheTuple is not None:
            BigWorld.cancelCallback(burstCacheTuple[0])
        else:
            burstCacheTuple = (0, 0, 0, 0)

        burst_window = _get_burst_window(attacker, burst_cfg)
        burstCallback = BigWorld.callback(
            burst_window,
            lambda: announce_burst(attackerID, defenderID, shotUsed, gunInstallationIndex)
        )
        core.burstCache[burstCacheKey] = (
            burstCallback,
            burstCacheTuple[1] + damage,
            burstCacheTuple[2] + (1 if damage > 0 else 0),
            burstCacheTuple[3] + 1
        )
    else:
        hitsDamage = 1 if damage > 0 else 0
        announce_damage(attackerID, defenderID, damage, hitsDamage, 1, shotUsed,
                        isSelfAttacker, isSelfDefender, isSpecAttacker, isSpecDefender,
                        gunInstallationIndex=gunInstallationIndex)
        if BattleReplay.g_replayCtrl.isPlaying:
            return
        if isSelfAttacker:
            broadcast_outgoing.handle_outgoing(attackerID, defenderID, damage, shotUsed, attacker, True, False, hitsDamage, 1)
            broadcast_black_gun.blackgun_on_hit(attackerID, defenderID, damage, shotUsed, True, False, hitsDamage, 1)
        elif spectatedIsAlly and isSpecAttacker:
            broadcast_outgoing.handle_outgoing(attackerID, defenderID, damage, shotUsed, attacker, False, True, hitsDamage, 1)
            broadcast_black_gun.blackgun_on_hit(attackerID, defenderID, damage, shotUsed, False, True, hitsDamage, 1)
