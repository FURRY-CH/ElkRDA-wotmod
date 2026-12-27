# -*- coding: utf-8 -*-
import BattleReplay
import BigWorld
from gui.mods.elk_rda import core

# 大口径广播伤害门槛：达到该伤害才广播完整伤害信息；不足时只广播装填时间。
_BIG_GUN_MIN_DAMAGE = 400


def flush_spg_damage(attackerID, key):
    if key not in core.spgDamageCache:
        return
    entry = core.spgDamageCache.pop(key)
    targetSet = entry[1]
    totalDamage = entry[2]
    shotUsed = entry[3]
    firstDefenderID = entry[4]
    prefix = entry[5] if len(entry) > 5 else u''
    cfg = core.ElkRDA_settings.get('announce_spg_damage') or {}
    if BattleReplay.g_replayCtrl.isPlaying or shotUsed is None:
        return
    BWP = BigWorld.player()
    if BWP is None or getattr(BWP, 'arena', None) is None:
        return
    try:
        if len(targetSet) >= 2:
            fmt = cfg.get('multi_format') or u''
            if not fmt:
                return
            msg = core.formatMessage(fmt, attackerID, firstDefenderID, totalDamage, len(targetSet), len(targetSet), shotUsed, extraSubst={'target_count': len(targetSet)})
            core._do_broadcast(prefix + msg, category='spg_damage')
            core.log('SPG', u'multi: %d targets -> broadcast' % len(targetSet))
        else:
            fmt = cfg.get('format') or u''
            if not fmt:
                return
            msg = core.formatMessage(fmt, attackerID, firstDefenderID, totalDamage, 1 if totalDamage > 0 else 0, 1, shotUsed)
            core._do_broadcast(prefix + msg, category='spg_damage')
            core.log('SPG', u'single: %d dmg -> broadcast' % totalDamage)
    except Exception:
        core.log_exc('SPG-FLUSH')


def reset_all():
    """换场时取消 SPG/出伤累计回调并清空缓存。"""
    for entry in list(core.spgDamageCache.values()):
        cb = entry[0] if entry else None
        if cb is not None:
            try:
                BigWorld.cancelCallback(cb)
            except Exception:
                pass
    core.spgDamageCache.clear()
    for entry in list(core.outgoingDamageCache.values()):
        cb = entry[0] if entry else None
        if cb is not None:
            try:
                BigWorld.cancelCallback(cb)
            except Exception:
                pass
    core.outgoingDamageCache.clear()


def handle_outgoing(attackerID, defenderID, damage, shotUsed, attacker,
                    isSelfDriving=True, isSpectator=False,
                    hitsDamage=None, hitsTotal=None):
    if hitsDamage is None:
        hitsDamage = 1 if damage > 0 else 0
    if hitsTotal is None:
        hitsTotal = 1

    prefix = u'' if isSelfDriving else core._getSpectatorPrefix()
    cfg = core.ElkRDA_settings.get('announce_outgoing_damage') or {}
    if not cfg.get('enabled', False):
        return
    threshold = cfg.get('min_damage', 800)
    spgOn = cfg.get('spg_broadcast_enabled', True)
    bigGunOn = cfg.get('big_gun_broadcast_enabled', True)
    if isSelfDriving or isSpectator:
        if spgOn and core.isPlayerSPG(attacker):
            spgKey = 'SPG#%s' % attackerID
            if spgKey in core.spgDamageCache:
                entry = core.spgDamageCache[spgKey]
                BigWorld.cancelCallback(entry[0])
                newTargets = set(entry[1])
                newTargets.add(defenderID)
                newDamage = entry[2] + damage
                firstShotUsed = entry[3]
                firstDefenderID = entry[4]
                firstPrefix = entry[5] if len(entry) > 5 else prefix
            else:
                newTargets = set([defenderID])
                newDamage = damage
                firstShotUsed = shotUsed
                firstDefenderID = defenderID
                firstPrefix = prefix
            callback = BigWorld.callback(0.3, lambda aID=attackerID, k=spgKey: flush_spg_damage(aID, k))
            core.spgDamageCache[spgKey] = (callback,
             newTargets,
             newDamage,
             firstShotUsed,
             firstDefenderID,
             firstPrefix)
            return
        if bigGunOn and core.isBigGunTank(attacker, shotUsed):
            pcfg = core.ElkRDA_settings.get('announce_big_gun_damage') or {}
            if damage >= _BIG_GUN_MIN_DAMAGE:
                pfmt = pcfg.get('format') or u''
                if pfmt:
                    pmsg = core.formatMessage(pfmt, attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed)
                    core._do_broadcast(prefix + pmsg, category='big_gun')
                    core.log('BIGGUN', u'%d dmg -> broadcast' % damage)
            else:
                pfmt = pcfg.get('reload_only_format') or u'我需 $reload'
                if pfmt:
                    pmsg = core.formatMessage(pfmt, attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed)
                    core._do_broadcast(prefix + pmsg, category='big_gun')
                    core.log('BIGGUN', u'%d dmg < %d -> reload-only broadcast'
                             % (damage, _BIG_GUN_MIN_DAMAGE))
            return
    outKey = '%s#%s' % (defenderID, attackerID)
    if outKey in core.outgoingDamageCache:
        prev = core.outgoingDamageCache[outKey]
        BigWorld.cancelCallback(prev[0])
        totalDamage = prev[1] + damage
        totalHits = prev[2] + hitsDamage
        totalShots = prev[3] + hitsTotal
        firstShotUsed = prev[4]
        thresholdReached = prev[5]
    else:
        totalDamage = damage
        totalHits = hitsDamage
        totalShots = hitsTotal
        firstShotUsed = shotUsed
        thresholdReached = False
    fmt = cfg.get('format') or u''
    if damage >= threshold:
        if outKey in core.outgoingDamageCache:
            del core.outgoingDamageCache[outKey]
        if fmt:
            msg = core.formatMessage(fmt, attackerID, defenderID,
                                     totalDamage, totalHits, totalShots, firstShotUsed)
            core._do_broadcast(prefix + msg, category='outgoing')
            core.log('OUTGOING', u'single: %d dmg / %d hits / %d shots -> broadcast'
                % (totalDamage, totalHits, totalShots))
        return
    if totalDamage >= threshold:
        thresholdReached = True
    if damage == 0 and thresholdReached:
        if outKey in core.outgoingDamageCache:
            del core.outgoingDamageCache[outKey]
        if fmt:
            msg = core.formatMessage(fmt, attackerID, defenderID, totalDamage, totalHits, totalShots, firstShotUsed)
            core._do_broadcast(prefix + msg, category='outgoing')
            core.log('OUTGOING', u'accumulated: %d dmg / %d hits / %d shots -> broadcast'
                % (totalDamage, totalHits, totalShots))
        return
    callback = BigWorld.callback(3, lambda aID=attackerID, dID=defenderID, k=outKey: flush_outgoing_damage(aID, dID, k))
    core.outgoingDamageCache[outKey] = (callback,
     totalDamage,
     totalHits,
     totalShots,
     firstShotUsed,
     thresholdReached)


def flush_outgoing_damage(attackerID, defenderID, key):
    if key not in core.outgoingDamageCache:
        return
    entry = core.outgoingDamageCache.pop(key)
    BWP = BigWorld.player()
    if BWP is None:
        return
    BWPA = getattr(BWP, 'arena', None)
    if BWPA is None:
        return
    spectatedID = BWP.inputHandler.ctrl.curVehicleID if core.ElkRDA_settings['spectator'] and not BWP.isVehicleAlive and hasattr(BWP.inputHandler.ctrl, 'curVehicleID') else None
    isSelfAttacker = attackerID == BWP.playerVehicleID
    isSpecAttacker = spectatedID is not None and attackerID == spectatedID
    spectatedIsAlly = False
    if isSpecAttacker and spectatedID is not None:
        specVehicle = BWPA.vehicles.get(spectatedID)
        if specVehicle is not None:
            spectatedIsAlly = specVehicle['team'] == BWP.team
    if not (isSelfAttacker or spectatedIsAlly and isSpecAttacker):
        return
    if BattleReplay.g_replayCtrl.isPlaying:
        return
    cfg = core.ElkRDA_settings.get('announce_outgoing_damage') or {}
    if not cfg.get('enabled', False) or not entry[5]:
        return
    fmt = cfg.get('format') or u''
    if not fmt:
        return
    prefix = u'' if isSelfAttacker else core._getSpectatorPrefix()
    try:
        msg = core.formatMessage(fmt, attackerID, defenderID, entry[1], entry[2], entry[3], entry[4])
        core._do_broadcast(prefix + msg, category='outgoing')
        core.log('OUTGOING', u'timeout: %d dmg / %d hits / %d shots -> broadcast'
            % (entry[1], entry[2], entry[3]))
    except Exception:
        core.log_exc('OUTGOING-FLUSH')