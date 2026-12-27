# -*- coding: utf-8 -*-
import time
import BattleReplay
import BigWorld
from gui.mods.elk_rda import core
_last_broadcast_time = 0.0
_last_broadcast_pct = 100.0
_INCOMING_MERGE_WINDOW = 3.0
_INCOMING_FAST_RELOAD_LIMIT = 7.0
_INCOMING_FAST_STOP_FIRE_TIMEOUT = 7.5
_incoming_timer = [None]
_incoming_token = [0]


def _cancel_incoming_timer():
    _incoming_token[0] += 1
    cb = _incoming_timer[0]
    _incoming_timer[0] = None
    if cb is not None:
        try:
            BigWorld.cancelCallback(cb)
        except Exception:
            pass


def _schedule_incoming_timeout(delay, fast):
    _cancel_incoming_timer()
    token = _incoming_token[0]
    _incoming_timer[0] = BigWorld.callback(
        delay, lambda: _on_incoming_timeout(token, fast))


def _on_incoming_timeout(token, fast):
    if token != _incoming_token[0]:
        return
    _incoming_timer[0] = None
    if not core.incomingDamageCache:
        core.incomingTimerActive = False
        return
    if fast:
        last = core.incomingDamageCache.get('lastFastHit', 0.0)
        remain = _INCOMING_FAST_STOP_FIRE_TIMEOUT - (time.time() - last)
        if remain > 0.05:
            _incoming_timer[0] = BigWorld.callback(
                remain, lambda: _on_incoming_timeout(token, True))
            return
        flush_incoming_damage(reason='fast_stop_fire')
    else:
        flush_incoming_damage(reason='timeout')


def _is_fast_reload_attacker(attackerID):
    try:
        est = core.getEffectiveReload(attackerID, is_self=False)
        return est is not None and 0 < float(est) <= _INCOMING_FAST_RELOAD_LIMIT
    except Exception:
        return False


def reset_health_flags():
    global _last_broadcast_time
    global _last_broadcast_pct
    _last_broadcast_time = 0.0
    _last_broadcast_pct = 100.0
    core.low_hp_50_used[0] = False
    core.low_hp_20_used[0] = False


def reset_incoming_state():
    """取消受击累计回调并清空缓存（换场调用）。"""
    _cancel_incoming_timer()
    core.incomingTimerActive = False
    core.incomingDamageCache.clear()


def flush_incoming_damage(reason='timeout'):
    _cancel_incoming_timer()
    core.incomingTimerActive = False
    cache = core.incomingDamageCache
    if not cache:
        return
    try:
        attackerID = cache.get('attackerID')
        defenderID = cache.get('defenderID')
        totalDamage = cache.get('damage', 0)
        totalHits = cache.get('hits', 0)
        totalShots = cache.get('shots', 0)
        shotUsed = cache.get('shotUsed')
        attackerSet = cache.get('attackerSet', set())
        isSpectator = cache.get('isSpectator', False)
        attackerCount = len(attackerSet)
        cfg = core.ElkRDA_settings.get('announce_incoming_damage') or {}
        fmt = cfg.get('format') or u''
        BWP = BigWorld.player()
        if (BWP is None or getattr(BWP, 'arena', None) is None):
            return
        if cfg.get('enabled', False) and fmt and not BattleReplay.g_replayCtrl.isPlaying and shotUsed is not None:
            if totalDamage >= cfg.get('min_damage', 700):
                prefix = core._getSpectatorPrefix() if isSpectator else u''
                msg = core.formatMessage(fmt, attackerID, defenderID, totalDamage, totalHits, totalShots, shotUsed, extraSubst={'attacker_count': attackerCount})
                core._do_broadcast(prefix + msg, category='incoming')
                core.log('INCOMING', u'%s: %d dmg from %d attackers -> broadcast'
                         % (reason, totalDamage, attackerCount))
            else:
                core.log('INCOMING', u'%s: %d dmg < threshold -> no broadcast'
                         % (reason, totalDamage))
    except Exception:
        core.log_exc('INCOMING-FLUSH')
    finally:
        cache.clear()


def trigger_incoming(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed, isSpectator = False):
    cfg = core.ElkRDA_settings.get('announce_incoming_damage') or {}
    if not cfg.get('enabled', False):
        return
    cache = core.incomingDamageCache
    is_fast = _is_fast_reload_attacker(attackerID)
    # 对方预估装填 <= 7 秒：取消 3 秒自动合并；下一发未击穿我时立即结算此前累计的伤害。
    if is_fast and damage <= 0:
        if (core.incomingTimerActive and cache.get('damage', 0) > 0
                and attackerID in cache.get('fastAttackers', set())):
            flush_incoming_damage(reason='fast_non_pen')
        return
    if shotUsed is None:
        return
    was_active = core.incomingTimerActive
    if not was_active:
        cache['attackerID'] = attackerID
        cache['defenderID'] = defenderID
        cache['shotUsed'] = shotUsed
        cache['damage'] = 0
        cache['hits'] = 0
        cache['shots'] = 0
        cache['attackerSet'] = set()
        cache['isSpectator'] = isSpectator
        cache['fastAttackers'] = set()
        cache['lastFastHit'] = 0.0
    elif cache.get('shotUsed') is None:
        cache['shotUsed'] = shotUsed
    if 'fastAttackers' not in cache:
        cache['fastAttackers'] = set()
    if 'lastFastHit' not in cache:
        cache['lastFastHit'] = 0.0
    cache['damage'] += damage
    cache['hits'] += hitsDamage
    cache['shots'] += hitsTotal
    cache['attackerSet'].add(attackerID)
    if is_fast:
        # 快装填目标：改为滑动等待“停止开火”（7 秒阈值 + 0.5 秒缓冲）。
        cache['fastAttackers'].add(attackerID)
        cache['lastFastHit'] = time.time()
        core.incomingTimerActive = True
        _schedule_incoming_timeout(_INCOMING_FAST_STOP_FIRE_TIMEOUT, True)
    elif not was_active:
        # 慢装填目标：保持原有从首次受击起固定 3 秒合并。
        core.incomingTimerActive = True
        _schedule_incoming_timeout(_INCOMING_MERGE_WINDOW, False)


def announce_spg_hit(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed, isSpectator):
    cfg = core.ElkRDA_settings.get('announce_spg') or {}
    if not cfg.get('enabled', False):
        return
    BWP = BigWorld.player()
    attacker = BWP.arena.vehicles.get(attackerID)
    if attacker is not None:
        if not cfg.get('only_spotted', False) or core.isVehicleSpotted(attackerID):
            if 'SPG' in attacker['vehicleType'].type.tags and core._isEnemyAttacker(attackerID):
                fmt = cfg.get('format') or u''
                if fmt:
                    msg = core.formatMessage(fmt, attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed)
                    prefix = core._getSpectatorPrefix() if isSpectator else u''
                    core._do_broadcast(prefix + msg, category='announce_spg')
                    core.log('SPG-HIT', u'enemy SPG hit %s for %d' % ('(spec)' if isSpectator else 'me', damage))


def check_health_milestones(vehicleID, newHealth, maxHealth, is_spectator=False):
    global _last_broadcast_time
    global _last_broadcast_pct
    # 切换追踪车辆（自己 ↔ 队友，或队友之间切换）时重置低血量状态
    if core.low_hp_tracked_id[0] != vehicleID:
        core.low_hp_tracked_id[0] = vehicleID
        reset_health_flags()
    if maxHealth <= 0 or newHealth <= 0 or BattleReplay.g_replayCtrl.isPlaying:
        return
    cfg = core.ElkRDA_settings.get('announce_low_health') or {}
    if not cfg.get('enabled', False):
        return
    prefix = core._getSpectatorPrefix() if is_spectator else u''
    high_threshold = cfg.get('threshold', 50)
    low_threshold = cfg.get('critical_threshold', 20)
    high_fmt = cfg.get('format') or u''
    low_fmt = cfg.get('critical_format') or high_fmt
    pct = newHealth * 100.0 / maxHealth
    pct_str = '{0:.1f}'.format(pct)
    if pct > high_threshold:
        if core.low_hp_50_used[0]:
            reset_health_flags()
            core.log('LOWHP', u'healed above %d%% -> reset flags' % high_threshold)
        return
    if pct <= low_threshold:
        if core.low_hp_20_used[0]:
            return
        core.low_hp_20_used[0] = True
        core.low_hp_50_used[0] = True
        if not low_fmt:
            return
        extraSubst = {'health_percent': pct_str}
        msg = core.formatMessage(low_fmt, None, vehicleID, 0, 0, 0, None, extraSubst=extraSubst)
        core._do_broadcast(prefix + msg, category='low_health')
        core.log('LOWHP', u'CRITICAL %s%% -> broadcast' % pct_str)
        return
    if not core.low_hp_50_used[0]:
        core.low_hp_50_used[0] = True
        _last_broadcast_time = time.time()
        _last_broadcast_pct = pct
        if high_fmt:
            extraSubst = {'health_percent': pct_str}
            msg = core.formatMessage(high_fmt, None, vehicleID, 0, 0, 0, None, extraSubst=extraSubst)
            core._do_broadcast(prefix + msg, category='low_health')
            core.log('LOWHP', u'%s%% -> broadcast (first < %d%%)' % (pct_str, high_threshold))
        return
    if _last_broadcast_pct - pct >= 10.0:
        now = time.time()
        if now - _last_broadcast_time >= 10.0:
            _last_broadcast_time = now
            _last_broadcast_pct = pct
            if high_fmt:
                extraSubst = {'health_percent': pct_str}
                msg = core.formatMessage(high_fmt, None, vehicleID, 0, 0, 0, None, extraSubst=extraSubst)
                core._do_broadcast(prefix + msg, category='low_health')
                core.log('LOWHP', u'%s%% -> broadcast (relative -10%%)' % pct_str)