# -*- coding: utf-8 -*-
"""
ElkRDA 本地提示模块。
负责：incoming / incoming_nodamage / outgoing / outgoing_nodamage 的本地显示。
"""
from gui.mods.elk_rda import core


def show_damage_hint(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed,
                     isSelfAttacker, isSelfDefender, isSpecDefender,
                     gunInstallationIndex=None):
    """受到伤害/造成伤害的本地提示"""
    if isSelfAttacker:
        if damage > 0:
            if core.ElkRDA_settings['outgoing']['enabled']:
                core.showMessage(core.formatMessage(
                    core.ElkRDA_settings['outgoing']['format'], attackerID, defenderID,
                    damage, hitsDamage, hitsTotal, shotUsed,
                    localHint=True, dirVehicleID=defenderID,
                    gunInstallationIndex=gunInstallationIndex
                ))
        elif core.ElkRDA_settings['outgoing_nodamage']['enabled']:
            core.showMessage(core.formatMessage(
                core.ElkRDA_settings['outgoing_nodamage']['format'], attackerID, defenderID,
                damage, hitsDamage, hitsTotal, shotUsed,
                localHint=True, dirVehicleID=defenderID,
                gunInstallationIndex=gunInstallationIndex
            ))
    if isSelfDefender or isSpecDefender:
        if not core.ElkRDA_settings['only_spotted'] or core.isVehicleSpotted(attackerID):
            if damage > 0:
                if core.ElkRDA_settings['incoming']['enabled']:
                    core.showMessage(core.formatMessage(
                        core.ElkRDA_settings['incoming']['format'], attackerID, defenderID,
                        damage, hitsDamage, hitsTotal, shotUsed,
                        localHint=True, gunInstallationIndex=gunInstallationIndex
                    ))
            elif core.ElkRDA_settings['incoming_nodamage']['enabled']:
                core.showMessage(core.formatMessage(
                    core.ElkRDA_settings['incoming_nodamage']['format'], attackerID, defenderID,
                    damage, hitsDamage, hitsTotal, shotUsed,
                    localHint=True, gunInstallationIndex=gunInstallationIndex
                ))
