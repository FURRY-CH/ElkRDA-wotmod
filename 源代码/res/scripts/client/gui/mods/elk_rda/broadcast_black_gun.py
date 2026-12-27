# -*- coding: utf-8 -*-
import math
import time
import BattleReplay
import BigWorld
from gui.mods.elk_rda import core

# 黑枪白名单不再依赖 mt_whitelist.txt：全部满足以下条件才排除黑枪广播：
# 百米精度 < 0.29、弹速 >= 1000 m/s、非坦歼型坦克、非 SPG 火炮。
_BLACKGUN_ACCURACY_LIMIT = 0.29
_BLACKGUN_SHELL_SPEED_LIMIT = 1000.0
# 车库快照：进入战斗后只读此快照，避免天梯等特殊模式的临时加成影响判定。
_garage_snapshot = [None]
_garage_installed = [False]
# 每次重新排窗口计时都会递增，旧回调即使未被成功取消也会因令牌不匹配被忽略
_window_token = [0]


def _angle_to_accuracy(angle):
    try:
        return math.tan(float(angle)) * 100.0
    except Exception:
        return None


def _factor_scalar(value, default=1.0):
    try:
        if isinstance(value, dict):
            for key in ('DEFAULT', 'default'):
                if key in value:
                    return _factor_scalar(value[key], default)
            for v in value.values():
                out = _factor_scalar(v, None)
                if out is not None:
                    return out
            return default
        if isinstance(value, (list, tuple)):
            if not value:
                return default
            return _factor_scalar(value[0], default)
        f = float(value)
        if f != f or f <= 0:
            return default
        return f
    except Exception:
        return default


def _shell_id(shot):
    try:
        return tuple(shot.shell.id)
    except Exception:
        return None


def _projectile_speed_factor():
    try:
        from items import vehicles
        return float(vehicles.g_cache.commonConfig['miscParams']['projectileSpeedFactor'])
    except Exception:
        return None


def _base_shell_speed(shotUsed):
    if shotUsed is None:
        return None
    try:
        factor = _projectile_speed_factor()
        if factor is None or factor <= 0:
            return None
        return float(shotUsed.speed) / factor
    except Exception:
        return None


def _base_accuracy(vtype):
    try:
        return _angle_to_accuracy(vtype.gun.shotDispersionAngle)
    except Exception:
        return None


def _build_garage_snapshot(vehicle):
    from gui.shared.items_parameters.params import VehicleParams
    from gui.shared.items_parameters.shell_params import ShellParams
    from gui.shared.items_parameters.functions import getVehicleFactors

    descr = vehicle.descriptor
    try:
        tank_name = core._strip_nation(descr.type.name)
    except Exception:
        try:
            tank_name = core._strip_nation(vehicle.type.name)
        except Exception:
            tank_name = ''

    params = VehicleParams(vehicle, None)
    disp = params.shotDispersionAngle
    if isinstance(disp, (list, tuple)):
        if not disp:
            raise ValueError('empty shotDispersionAngle')
        angle = disp[0]
    else:
        angle = disp
    accuracy = _angle_to_accuracy(angle)
    if accuracy is None:
        raise ValueError('invalid shotDispersionAngle')

    speed_factor = 1.0
    try:
        factors = getVehicleFactors(vehicle, None)
        speed_factor = _factor_scalar(factors.get('gun/shots/speed', 1.0), 1.0)
    except Exception:
        core.log_exc('BLACKGUN-GARAGE-FACTORS')

    speeds = {}
    try:
        shots = descr.gun.shots
    except Exception:
        shots = ()
    for shot in shots:
        try:
            sid = _shell_id(shot)
            if sid is None:
                continue
            base_speed = None
            try:
                base_speed = ShellParams(shot.shell, descr).shotSpeed
            except Exception:
                base_speed = None
            if base_speed is None:
                base_speed = _base_shell_speed(shot)
            if base_speed is None:
                continue
            speeds[sid] = float(base_speed) * speed_factor
        except Exception:
            continue

    return {
        'tank_name': tank_name,
        'accuracy': accuracy,
        'speeds': speeds,
        'updated_at': time.time(),
    }


def refresh_garage_snapshot(reason=''):
    try:
        from CurrentVehicle import g_currentVehicle
        vehicle = g_currentVehicle.item
        if vehicle is None:
            return False
        snap = _build_garage_snapshot(vehicle)
        _garage_snapshot[0] = snap
        speeds_txt = u','.join([u'%.0f' % v for v in snap.get('speeds', {}).values()])
        core.log('BLACKGUN', u'garage snapshot(%s): tank=%s accuracy=%.3f speeds=[%s]'
                 % (reason, snap.get('tank_name'), snap.get('accuracy'), speeds_txt))
        return True
    except Exception:
        core.log_exc('BLACKGUN-GARAGE')
        return False


def _on_garage_changed(*args):
    refresh_garage_snapshot('changed')


def install():
    if _garage_installed[0]:
        return
    _garage_installed[0] = True
    try:
        from CurrentVehicle import g_currentVehicle
        g_currentVehicle.onChanged += _on_garage_changed
    except Exception:
        core.log_exc('BLACKGUN-GARAGE-HOOK')
    refresh_garage_snapshot('install')
    try:
        # 启动时车库车辆可能还没选好，短暂延迟后再取一次
        BigWorld.callback(2.0, lambda: refresh_garage_snapshot('delayed'))
    except Exception:
        pass


def _get_blackgun_stats(vtype, shotUsed, isSelfDriving):
    accuracy = None
    speed = None
    source = 'base'
    if isSelfDriving:
        snap = _garage_snapshot[0]
        if snap:
            try:
                battle_name = core._strip_nation(vtype.type.name)
            except Exception:
                battle_name = ''
            snap_name = snap.get('tank_name') or ''
            if not snap_name or not battle_name or snap_name == battle_name:
                accuracy = snap.get('accuracy')
                sid = _shell_id(shotUsed)
                if sid is not None:
                    speed = (snap.get('speeds') or {}).get(sid)
                if accuracy is not None or speed is not None:
                    source = 'garage'
            else:
                core.log('BLACKGUN', u'garage snapshot tank mismatch: snapshot=%s battle=%s -> base'
                         % (snap_name, battle_name))
    if accuracy is None:
        accuracy = _base_accuracy(vtype)
    if speed is None:
        speed = _base_shell_speed(shotUsed)
    return accuracy, speed, source


def _is_rule_exempt(vtype, shotUsed, isSelfDriving):
    try:
        tags = vtype.type.tags
        is_td = 'AT-SPG' in tags
        is_spg = 'SPG' in tags
    except Exception:
        return False
    accuracy, speed, source = _get_blackgun_stats(vtype, shotUsed, isSelfDriving)
    if accuracy is None or speed is None:
        core.log('BLACKGUN', u'rule check: source=%s accuracy=%s speed=%s -> cannot exempt'
                 % (source, accuracy, speed))
        return False
    exempt = ((not is_td) and (not is_spg) and
              accuracy < _BLACKGUN_ACCURACY_LIMIT and
              speed >= _BLACKGUN_SHELL_SPEED_LIMIT)
    core.log('BLACKGUN', u'rule check: source=%s acc=%.3f speed=%.0f td=%s spg=%s -> %s'
             % (source, accuracy, speed, is_td, is_spg,
                u'exempt(silent)' if exempt else u'not exempt'))
    return exempt


def _is_lt_152mm(shotUsed):
    if shotUsed is None:
        return True
    try:
        caliber = shotUsed.shell.caliber
    except Exception:
        return True
    try:
        return caliber >= core.BLACKGUN_LT_152MM_CALIBER
    except Exception:
        return True


def _is_fully_excluded(vtype, shotUsed):
    try:
        name = core._strip_nation(vtype.type.name)
    except Exception:
        return False

    if name in core.BLACKGUN_FULLY_EXCLUDE_TANKS:
        return True

    if name in core.BLACKGUN_LT_152MM_EXCLUDE_TANKS:
        return _is_lt_152mm(shotUsed)

    return False


def _cancel_window_cb():
    _window_token[0] += 1
    if core._blackgun_window['cb_window'] is not None:
        try:
            BigWorld.cancelCallback(core._blackgun_window['cb_window'])
        except Exception:
            pass
        core._blackgun_window['cb_window'] = None


def _calc_window_secs(attackerID, isSelfDriving):
    window_secs = 60.0
    try:
        # 黑枪窗口基准装填：弹匣/弹鼓/自动炮取短装填，其余取有效装填；
        # 窗口 = 基准装填 + 2.5s 缓冲（2.5s 只延在短装填上，不延在完整装填上）。
        eff = core.getBlackGunReload(attackerID, isSelfDriving)
        if eff is not None and eff > 0:
            window_secs = eff + 2.5
    except Exception:
        pass
    return window_secs


def _schedule_window_timeout(window_secs):
    _cancel_window_cb()
    token = _window_token[0]
    core._blackgun_window['cb_window'] = BigWorld.callback(
        window_secs, lambda: _on_window_timeout(token))


def _on_window_timeout(token):
    if token != _window_token[0]:
        return
    if not core._blackgun_window['active']:
        return
    core._blackgun_window['cb_window'] = None
    _flush(u'window_timeout')


def reset_all():
    _cancel_window_cb()
    core._blackgun_window['active'] = False
    core._blackgun_window['attacker_id'] = None
    core._blackgun_window['start_time'] = 0.0
    core._blackgun_window['targets'] = {}
    core._blackgun_window['shot_used'] = None
    core._blackgun_window['is_self'] = False
    core._blackgun_window['window_secs'] = 60.0


def _flush(reason):
    if not core._blackgun_window['active']:
        return

    attacker_id = core._blackgun_window['attacker_id']
    targets = core._blackgun_window['targets']
    shot_used = core._blackgun_window['shot_used']
    is_self_driving = core._blackgun_window['is_self']
    window_secs = core._blackgun_window['window_secs']

    reset_all()

    if not targets:
        core.log('BLACKGUN', u'window closed (%s): no accumulated target -> silent' % reason)
        return

    cfg = core.ElkRDA_settings.get('announce_black_gun') or {}

    BWP = BigWorld.player()
    if BWP is None:
        return
    BWPA = getattr(BWP, 'arena', None)
    if BWPA is None:
        return
    if BWPA.vehicles.get(attacker_id) is None:
        core.log('BLACKGUN', u'window closed (%s): attacker %s gone -> silent'
            % (reason, attacker_id))
        return

    prefix = u'' if is_self_driving else core._getSpectatorPrefix()

    window_str = str(int(round(window_secs)))

    if len(targets) == 1:
        target_id = targets.keys()[0]
        t = targets[target_id]
        if BWPA.vehicles.get(target_id) is None:
            core.log('BLACKGUN', u'window closed (%s): target gone -> silent' % reason)
            return

        fmt = cfg.get('format') or u''
        if not fmt:
            return

        avg_dist = int(round(t['sum_dist'] / t['hits'])) if t['hits'] else t['last_dist']
        try:
            msg = core.formatMessage(fmt, attacker_id, target_id,
                                 t['damage'], t.get('hits_damage', t['hits']),
                                 t.get('shots', t['hits']), shot_used,
                                 extraSubst={
                                     'distance': str(avg_dist),
                                     'window_secs': window_str
                                 })
        except Exception:
            core.log_exc('BLACKGUN-FMT')
            return

        core._do_broadcast(prefix + msg, category='black_gun')
        core.log('BLACKGUN', u'window closed (%s): single target %d dmg / %d hits / avg_dist=%dm -> broadcast'
            % (reason, t['damage'], t['hits'], avg_dist))
    else:
        fmt = cfg.get('multi_format') or u''
        if not fmt:
            core.log('BLACKGUN', u'window closed (%s): multi target but no multi_format' % reason)
            return

        total_damage = 0
        total_hits = 0
        total_hits_damage = 0
        total_shots = 0
        for tid, t in targets.iteritems():
            total_damage += t['damage']
            total_hits += t['hits']
            total_hits_damage += t.get('hits_damage', t['hits'])
            total_shots += t.get('shots', t['hits'])

        if total_hits <= 0:
            core.log('BLACKGUN', u'window closed (%s): multi target 0 hits -> silent' % reason)
            return

        report_dist = int(cfg.get('min_distance', 300))

        placeholder_defender = None
        for tid in targets.keys():
            if BWPA.vehicles.get(tid) is not None:
                placeholder_defender = tid
                break
        if placeholder_defender is None:
            core.log('BLACKGUN', u'window closed (%s): all targets gone -> silent' % reason)
            return

        try:
            msg = core.formatMessage(fmt, attacker_id, placeholder_defender,
                                 total_damage, total_hits_damage, total_shots, shot_used,
                                 extraSubst={
                                     'distance': str(report_dist),
                                     'attacker_count': str(len(targets)),
                                     'window_secs': window_str
                                 })
        except Exception:
            core.log_exc('BLACKGUN-FMT')
            return

        core._do_broadcast(prefix + msg, category='black_gun')
        core.log('BLACKGUN', u'window closed (%s): multi target %d dmg / %d hits / %d enemies / >%dm -> broadcast'
            % (reason, total_damage, total_hits, len(targets), report_dist))


def blackgun_on_hit(attackerID, defenderID, damage, shotUsed, isSelfDriving, isSpectator,
                    hitsDamage=None, hitsTotal=None):
    if hitsDamage is None:
        hitsDamage = 1 if damage > 0 else 0
    if hitsTotal is None:
        hitsTotal = 1
    cfg = core.ElkRDA_settings.get('announce_black_gun') or {}
    if not cfg.get('enabled', False):
        return
    if BattleReplay.g_replayCtrl.isPlaying:
        return

    tanks_inline = cfg.get('tanks') or []

    BWP = BigWorld.player()
    if BWP is None:
        return
    BWPA = getattr(BWP, 'arena', None)
    if BWPA is None:
        return
    attacker = BWPA.vehicles.get(attackerID)
    defender = BWPA.vehicles.get(defenderID)
    if attacker is None or defender is None:
        return
    vtype = attacker['vehicleType']
    if vtype is None:
        return

    try:
        if vtype.level < int(cfg.get('min_tier', 7)):
            return
    except Exception:
        return

    try:
        tags = vtype.type.tags
        if ('AT-SPG' in tags) or ('SPG' in tags):
            return
    except Exception:
        return

    if _is_fully_excluded(vtype, shotUsed):
        return

    tank_classes = cfg.get('tank_classes') or []
    is_exempt = False

    try:
        pure_name = core._strip_nation(vtype.type.name)
    except Exception:
        pure_name = ''

    try:
        if tanks_inline and pure_name in tanks_inline:
            is_exempt = True
    except Exception:
        pass
    if not is_exempt and tank_classes:
        try:
            tags = vtype.type.tags
            for tc in tank_classes:
                if tc in tags:
                    is_exempt = True
                    break
        except Exception:
            pass
    if is_exempt:
        return

    if _is_rule_exempt(vtype, shotUsed, isSelfDriving):
        return

    atk_pos = core._getVehiclePos2D(attackerID)
    def_pos = core._getVehiclePos2D(defenderID)
    if atk_pos is None or def_pos is None:
        return
    dx = atk_pos[0] - def_pos[0]
    dz = atk_pos[1] - def_pos[1]
    dist = (dx * dx + dz * dz) ** 0.5
    distance = int(round(dist))
    min_distance = float(cfg.get('min_distance', 300))

    if core._blackgun_window['active'] and core._blackgun_window['attacker_id'] != attackerID:
        core.log('BLACKGUN', u'attacker changed %s -> %s, flush'
            % (core._blackgun_window['attacker_id'], attackerID))
        _flush(u'attacker_changed')

    opened = False
    if not core._blackgun_window['active']:
        if damage < 1:
            if dist > min_distance:
                fmt = cfg.get('nodamage_format') or u''
                if fmt:
                    try:
                        msg = core.formatMessage(fmt, attackerID, defenderID,
                                             0, 0, 1, shotUsed,
                                             extraSubst={'distance': str(distance)})
                        prefix = u'' if isSelfDriving else core._getSpectatorPrefix()
                        core._do_broadcast(prefix + msg, category='black_gun')
                        core.log('BLACKGUN', u'pre-window nodamage: dist=%dm -> broadcast'
                            % distance)
                    except Exception:
                        core.log_exc('BLACKGUN-NODMG')
            return

        core._blackgun_window['active'] = True
        core._blackgun_window['attacker_id'] = attackerID
        core._blackgun_window['start_time'] = time.time()
        core._blackgun_window['targets'] = {}
        core._blackgun_window['shot_used'] = shotUsed
        core._blackgun_window['is_self'] = isSelfDriving
        opened = True

    if damage > 0 and dist > min_distance:
        t = core._blackgun_window['targets'].get(defenderID)
        if t is None:
            t = {'damage': 0, 'hits': 0, 'hits_damage': 0, 'shots': 0,
                 'sum_dist': 0.0, 'last_dist': 0}
            core._blackgun_window['targets'][defenderID] = t
        t['damage'] += damage
        t['hits'] += 1
        try:
            t['hits_damage'] += max(0, int(hitsDamage))
            t['shots'] += max(0, int(hitsTotal))
        except Exception:
            t['hits_damage'] += 1 if damage > 0 else 0
            t['shots'] += 1
        t['sum_dist'] += distance
        t['last_dist'] = distance
        if shotUsed is not None:
            core._blackgun_window['shot_used'] = shotUsed

    # 每一发命中都从该发重新计时（滑动窗口）：取消上一发的回调，按本发装填重排。
    window_secs = _calc_window_secs(attackerID, isSelfDriving)
    core._blackgun_window['window_secs'] = window_secs
    core._blackgun_window['start_time'] = time.time()
    _schedule_window_timeout(window_secs)
    if opened:
        core.log('BLACKGUN', u'window opened: attacker=%s, first dmg=%d, dist=%dm, window=%.1fs'
            % (attackerID, damage, distance, window_secs))
    else:
        core.log('BLACKGUN', u'window timer reset: attacker=%s, dmg=%d, dist=%dm, window=%.1fs'
            % (attackerID, damage, distance, window_secs))