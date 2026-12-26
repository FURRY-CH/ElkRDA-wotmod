# -*- coding: utf-8 -*-
import time
import ResMgr
import BattleReplay
import BigWorld
from gui.mods.elk_rda import core

_BUILTIN_WHITELIST_PATH = 'scripts/client/gui/mods/elk_rda/mt_whitelist.txt'
# 内置白名单随 wotmod 打包、运行期不变；首次读取后缓存，避免每次命中都解析文件
_whitelist_cache = [None]
# 每次重新排窗口计时都会递增，旧回调即使未被成功取消也会因令牌不匹配被忽略
_window_token = [0]


def _parse_whitelist_text(text):
    names = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        hash_pos = line.find('#')
        if hash_pos >= 0:
            line = line[:hash_pos].strip()
        if line:
            names.add(line)
    return names


def _load_whitelist():
    cached = _whitelist_cache[0]
    if cached is not None:
        return cached
    builtin_names = set()
    try:
        # 不同版本 ResMgr API 不同，直接 openSection，返回 None 即不存在
        data = None
        try:
            data = ResMgr.openSection(_BUILTIN_WHITELIST_PATH)
        except Exception:
            data = None
        if data is not None:
            try:
                text = data.asString
            except Exception:
                text = data.asBinary.decode('utf-8')
            builtin_names = _parse_whitelist_text(text)
            core.log('BLACKGUN', u'builtin whitelist loaded: %d name(s)' % len(builtin_names))
        else:
            core.log('BLACKGUN', u'whitelist file not found: %s' % _BUILTIN_WHITELIST_PATH)
    except Exception:
        core.log_exc('BLACKGUN-WL-BUILTIN')

    if not builtin_names:
        core.log('BLACKGUN', u'no whitelist loaded (builtin missing/empty)')

    result = frozenset(builtin_names)
    _whitelist_cache[0] = result
    return result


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
    BWPA = BWP.arena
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
                                 t['damage'], 1, 1, shot_used,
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
        for tid, t in targets.iteritems():
            total_damage += t['damage']
            total_hits += t['hits']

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
                                 total_damage, 1, 1, shot_used,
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


def blackgun_on_hit(attackerID, defenderID, damage, shotUsed, isSelfDriving, isSpectator):
    cfg = core.ElkRDA_settings.get('announce_black_gun') or {}
    if not cfg.get('enabled', False):
        return
    if BattleReplay.g_replayCtrl.isPlaying:
        return

    tanks_inline = cfg.get('tanks') or []
    whitelist = _load_whitelist()
    if not whitelist and not tanks_inline:
        return

    BWP = BigWorld.player()
    BWPA = BWP.arena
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
    if not is_exempt and whitelist:
        try:
            if pure_name in whitelist:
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
            t = {'damage': 0, 'hits': 0, 'sum_dist': 0.0, 'last_dist': 0}
            core._blackgun_window['targets'][defenderID] = t
        t['damage'] += damage
        t['hits'] += 1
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