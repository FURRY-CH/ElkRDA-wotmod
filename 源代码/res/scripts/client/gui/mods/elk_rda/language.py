# -*- coding: utf-8 -*-
"""ElkRDA 多语言模块。

支持三种语言：zh-cn（简体中文）、zh-tw（繁体中文）、en（英语）。

语言自动跟随《坦克世界》客户端语言：
- 客户端为简体中文 -> zh-cn，繁体中文 -> zh-tw，英语 -> en；
- 客户端为其他语言（俄语、波兰语等）或无法识别 -> 统一回退 en。

两类可本地化文本：
1. UI 字符串与代码片段（设置窗口标签、观战前缀、连发击穿描述等）
   -> 存放在 STRINGS，通过 tr(key, *args) 读取。
2. 消息模板（配置里的 format / multi_format / critical_format 等文本字段）
   -> 存放在 TEMPLATES，按语言覆盖默认配置（default_config.json 为 zh-cn 主本）。

当前语言保存在 ElkRDA_settings['language']；客户端语言变化时，JSON 中的模板字段
（广播语句、本地提示格式等）会全部重写为目标语言默认值；语言未变化时保留用户
自定义的模板。
"""
import copy

DEFAULT_LANG = 'zh-cn'
LANG_CODES = frozenset(('zh-cn', 'zh-tw', 'en'))

_current = [DEFAULT_LANG]
_client_code = [u'']


# ---------------------------------------------------------------------------
# 1) UI 字符串与代码片段（zh-cn 为主本；zh-tw / en 提供翻译）
# ---------------------------------------------------------------------------
STRINGS = {
    'zh-cn': {
        'mod_display_name': u'ElkRDA 伤害播报',
        # 分区标题
        'section_global': u'全局',
        'section_local_hints': u'本地提示',
        'section_team_broadcast': u'团队广播',
        'section_special': u'特殊事件广播',
        'section_priority': u'广播优先级（逐行选功能，特殊事件广播不参与）',
        'section_taunt': u'群体嘲讽',
        'section_black_gun': u'黑枪广播',
        'section_reload': u'装填估算',
        'section_log': u'日志',
        # 全局 / 本地
        'opt_spectator': u'观战模式',
        'opt_only_spotted': u'仅已点亮攻击者',
        'opt_real_damage_roll': u'显示真实伤害浮动（HE/击杀等）',
        'opt_incoming_enabled': u'显示受到伤害',
        'opt_incoming_nodamage': u'显示受到伤害：未击穿',
        'opt_outgoing_enabled': u'显示造成伤害',
        'opt_outgoing_nodamage': u'显示造成伤害：未击穿',
        'opt_burst_compression': u'连发压缩',
        'opt_burst_window': u'弹夹车合并窗口（秒）',
        'opt_announce_spg': u'敌方火炮提示',
        # 实测装填（数秒）开关
        'section_measured_reload': u'实测装填（数秒）',
        'measured_reload_warn1': u'本功能可能违反游戏规则，存在账号封禁风险。',
        'measured_reload_warn2': u'启用即表示你已阅读并同意：由此产生的一切后果（含封号）由你本人承担，与作者无关。',
        'opt_measured_reload_consent': u'我已阅读并同意上述风险提示，开启实测装填（责任自负）',
        # 团队广播
        'opt_incoming_broadcast': u'广播：受到伤害',
        'opt_incoming_broadcast_min': u'受到伤害广播阈值',
        'opt_outgoing_broadcast': u'广播：造成伤害',
        'opt_outgoing_broadcast_min': u'造成伤害广播阈值',
        'opt_spg_broadcast': u'广播：火炮专属',
        'opt_big_gun_broadcast': u'广播：大口径专属',
        'opt_low_health_broadcast': u'广播：低血量',
        'opt_low_health_threshold': u'低血量预警阈值（%）',
        'opt_low_health_critical': u'低血量致命阈值（%）',
        # 特殊事件
        'opt_ammo_rack': u'广播：弹药架殉爆',
        'opt_fire': u'广播：起火',
        'opt_ramming': u'广播：撞击',
        'opt_fall': u'广播：坠落',
        # 优先级
        'priority_none': u'无',
        'priority_incoming': u'受到伤害',
        'priority_low_health': u'低血量预警',
        'priority_announce_spg': u'敌方火炮',
        'priority_outgoing': u'造成伤害',
        'priority_big_gun': u'大口径',
        'priority_black_gun': u'黑枪',
        'priority_spg_damage': u'火炮伤害',
        'priority_nth': u'第 %d 优先',
        'class_light': u'轻坦',
        'class_medium': u'中坦',
        'class_heavy': u'重坦',
        'class_td': u'坦歼',
        'class_spg': u'火炮',
        # 群体嘲讽
        'opt_taunt_enabled': u'启用群体嘲讽',
        'taunt_batch_threshold': u'第 %d 批伤害阈值',
        'taunt_batch_text': u'第 %d 批广播语句',
        # 装填估算
        'opt_reload_skill': u'乘员技能（%）',
        'opt_reload_vent': u'通风配件',
        'opt_reload_rammer': u'输弹配件',
        'opt_reload_ration': u'大补给（+10% 乘员技能）',
        'reload_none': u'无',
        'reload_vent_white5': u'白通风 5%',
        'reload_vent_white6': u'白通风 6%',
        'reload_vent_red': u'红通风 7.5%',
        'reload_vent_purple': u'紫通风 8.5%',
        'reload_rammer_white10': u'白输弹 10%',
        'reload_rammer_white115': u'白输弹 11.5%',
        'reload_rammer_red': u'红输弹 12.5%',
        'reload_rammer_purple': u'紫输弹 13.5%',
        # 黑枪 / 日志
        'black_gun_min_dist': u'最小射程（米）',
        'opt_logging': u'启用日志',
        'opt_logging_rotate': u'每小时清空日志',
        # core 片段
        'spectator_prefix': u'[观战: %s] ',
        'spectator_prefix_short': u'[观战] ',
        'burst_all_pen': u'全部击穿',
        'burst_none_pen': u'全部未击穿',
        'burst_some_pen': u'其中 %d 发击穿',
        'unknown': u'未知',
        'spg_dir_unknown': u'未知方向',
        'ares_heat_fmt': u'热量 %.0f%%',
        'ares_placeholder': u'[热量机制]',
        'ares_residue_words': [u'我需', u'约需'],
    },
    'zh-tw': {
        'mod_display_name': u'ElkRDA 傷害播報',
        'section_global': u'全域',
        'section_local_hints': u'本機提示',
        'section_team_broadcast': u'團隊廣播',
        'section_special': u'特殊事件廣播',
        'section_priority': u'廣播優先級（逐行選功能，特殊事件廣播不參與）',
        'section_taunt': u'群體嘲諷',
        'section_black_gun': u'黑槍廣播',
        'section_reload': u'裝填估算',
        'section_log': u'日誌',
        'opt_spectator': u'觀戰模式',
        'opt_only_spotted': u'僅已點亮攻擊者',
        'opt_real_damage_roll': u'顯示真實傷害浮動（HE/擊殺等）',
        'opt_incoming_enabled': u'顯示受到傷害',
        'opt_incoming_nodamage': u'顯示受到傷害：未擊穿',
        'opt_outgoing_enabled': u'顯示造成傷害',
        'opt_outgoing_nodamage': u'顯示造成傷害：未擊穿',
        'opt_burst_compression': u'連發壓縮',
        'opt_burst_window': u'彈匣車合併視窗（秒）',
        'opt_announce_spg': u'敵方火炮提示',
        # 實測裝填（數秒）解鎖
        'section_measured_reload': u'實測裝填（數秒）',
        'measured_reload_warn1': u'本功能可能違反遊戲規則，存在帳號封禁風險。',
        'measured_reload_warn2': u'啟用即表示你已閱讀並同意：由此產生的一切後果（含封號）由你本人承擔，與作者無關。',
        'opt_measured_reload_consent': u'我已閱讀並同意上述風險提示，開啟實測裝填（責任自負）',
        'opt_incoming_broadcast': u'廣播：受到傷害',
        'opt_incoming_broadcast_min': u'受到傷害廣播閾值',
        'opt_outgoing_broadcast': u'廣播：造成傷害',
        'opt_outgoing_broadcast_min': u'造成傷害廣播閾值',
        'opt_spg_broadcast': u'廣播：火炮專屬',
        'opt_big_gun_broadcast': u'廣播：大口徑專屬',
        'opt_low_health_broadcast': u'廣播：低血量',
        'opt_low_health_threshold': u'低血量預警閾值（%）',
        'opt_low_health_critical': u'低血量致命閾值（%）',
        'opt_ammo_rack': u'廣播：彈藥架殉爆',
        'opt_fire': u'廣播：起火',
        'opt_ramming': u'廣播：撞擊',
        'opt_fall': u'廣播：墜落',
        'priority_none': u'無',
        'priority_incoming': u'受到傷害',
        'priority_low_health': u'低血量預警',
        'priority_announce_spg': u'敵方火炮',
        'priority_outgoing': u'造成傷害',
        'priority_big_gun': u'大口徑',
        'priority_black_gun': u'黑槍',
        'priority_spg_damage': u'火炮傷害',
        'priority_nth': u'第 %d 優先',
        'class_light': u'輕坦',
        'class_medium': u'中坦',
        'class_heavy': u'重坦',
        'class_td': u'坦殲',
        'class_spg': u'火炮',
        'opt_taunt_enabled': u'啟用群體嘲諷',
        'taunt_batch_threshold': u'第 %d 批傷害閾值',
        'taunt_batch_text': u'第 %d 批廣播語句',
        'opt_reload_skill': u'乘員技能（%）',
        'opt_reload_vent': u'通風配件',
        'opt_reload_rammer': u'輸彈配件',
        'opt_reload_ration': u'大補給（+10% 乘員技能）',
        'reload_none': u'無',
        'reload_vent_white5': u'白通風 5%',
        'reload_vent_white6': u'白通風 6%',
        'reload_vent_red': u'紅通風 7.5%',
        'reload_vent_purple': u'紫通風 8.5%',
        'reload_rammer_white10': u'白輸彈 10%',
        'reload_rammer_white115': u'白輸彈 11.5%',
        'reload_rammer_red': u'紅輸彈 12.5%',
        'reload_rammer_purple': u'紫輸彈 13.5%',
        'black_gun_min_dist': u'最小射程（米）',
        'opt_logging': u'啟用日誌',
        'opt_logging_rotate': u'每小時清空日誌',
        'spectator_prefix': u'[觀戰: %s] ',
        'spectator_prefix_short': u'[觀戰] ',
        'burst_all_pen': u'全部擊穿',
        'burst_none_pen': u'全部未擊穿',
        'burst_some_pen': u'其中 %d 發擊穿',
        'unknown': u'未知',
        'spg_dir_unknown': u'未知方向',
        'ares_heat_fmt': u'熱量 %.0f%%',
        'ares_placeholder': u'[熱量機制]',
        'ares_residue_words': [u'我需', u'約需'],
    },
    'en': {
        'mod_display_name': u'ElkRDA Damage Announcer',
        'section_global': u'Global',
        'section_local_hints': u'Local hints',
        'section_team_broadcast': u'Team broadcast',
        'section_special': u'Special event broadcast',
        'section_priority': u'Broadcast priority (pick per row; special events excluded)',
        'section_taunt': u'Group taunt',
        'section_black_gun': u'Sniper broadcast',
        'section_reload': u'Reload estimate',
        'section_log': u'Log',
        'opt_spectator': u'Spectator mode',
        'opt_only_spotted': u'Only spotted attackers',
        'opt_real_damage_roll': u'Show real damage roll (HE/kill, etc.)',
        'opt_incoming_enabled': u'Show incoming damage',
        'opt_incoming_nodamage': u'Show incoming damage: no penetration',
        'opt_outgoing_enabled': u'Show outgoing damage',
        'opt_outgoing_nodamage': u'Show outgoing damage: no penetration',
        'opt_burst_compression': u'Burst compression',
        'opt_burst_window': u'Auto-loader merge window (sec)',
        'opt_announce_spg': u'Enemy SPG alert',
        # measured reload (count-seconds) unlock
        'section_measured_reload': u'Measured reload (count-seconds)',
        'measured_reload_warn1': u'This feature may violate game rules and risks an account ban.',
        'measured_reload_warn2': u'By enabling it you confirm that you accept all consequences (including a ban) yourself; the author is not responsible.',
        'opt_measured_reload_consent': u'I have read and accept the risk above; enable measured reload (at my own responsibility)',
        'opt_incoming_broadcast': u'Broadcast: incoming damage',
        'opt_incoming_broadcast_min': u'Incoming damage threshold',
        'opt_outgoing_broadcast': u'Broadcast: outgoing damage',
        'opt_outgoing_broadcast_min': u'Outgoing damage threshold',
        'opt_spg_broadcast': u'Broadcast: SPG exclusive',
        'opt_big_gun_broadcast': u'Broadcast: big caliber exclusive',
        'opt_low_health_broadcast': u'Broadcast: low health',
        'opt_low_health_threshold': u'Low health alert threshold (%)',
        'opt_low_health_critical': u'Low health critical threshold (%)',
        'opt_ammo_rack': u'Broadcast: ammo rack detonation',
        'opt_fire': u'Broadcast: fire',
        'opt_ramming': u'Broadcast: ramming',
        'opt_fall': u'Broadcast: fall',
        'priority_none': u'None',
        'priority_incoming': u'Incoming damage',
        'priority_low_health': u'Low health alert',
        'priority_announce_spg': u'Enemy SPG',
        'priority_outgoing': u'Outgoing damage',
        'priority_big_gun': u'Big caliber',
        'priority_black_gun': u'Sniper fire',
        'priority_spg_damage': u'SPG damage',
        'priority_nth': u'Priority %d',
        'class_light': u'Light tank',
        'class_medium': u'Medium tank',
        'class_heavy': u'Heavy tank',
        'class_td': u'Tank destroyer',
        'class_spg': u'SPG',
        'opt_taunt_enabled': u'Enable group taunt',
        'taunt_batch_threshold': u'Batch %d damage threshold',
        'taunt_batch_text': u'Batch %d broadcast message',
        'opt_reload_skill': u'Crew skill (%)',
        'opt_reload_vent': u'Ventilation',
        'opt_reload_rammer': u'Rammer',
        'opt_reload_ration': u'Large consumable (+10% crew)',
        'reload_none': u'None',
        'reload_vent_white5': u'White ventilation 5%',
        'reload_vent_white6': u'White ventilation 6%',
        'reload_vent_red': u'Red ventilation 7.5%',
        'reload_vent_purple': u'Purple ventilation 8.5%',
        'reload_rammer_white10': u'White rammer 10%',
        'reload_rammer_white115': u'White rammer 11.5%',
        'reload_rammer_red': u'Red rammer 12.5%',
        'reload_rammer_purple': u'Purple rammer 13.5%',
        'black_gun_min_dist': u'Min range (m)',
        'opt_logging': u'Enable logging',
        'opt_logging_rotate': u'Clear log hourly',
        'spectator_prefix': u'[Spectating: %s] ',
        'spectator_prefix_short': u'[Spectating] ',
        'burst_all_pen': u'all penetrated',
        'burst_none_pen': u'none penetrated',
        'burst_some_pen': u'%d penetrated',
        'unknown': u'Unknown',
        'spg_dir_unknown': u'Unknown',
        'ares_heat_fmt': u'Heat %.0f%%',
        'ares_placeholder': u'[Heat mechanic]',
        'ares_residue_words': [u'I need', u'needs'],
    },
}


# ---------------------------------------------------------------------------
# 2) 消息模板覆盖：zh-cn 留空（使用 default_config.json 主本），
#    zh-tw / en 给出每个文本字段的对应翻译（必须覆盖全部字段，
#    否则切换语言时未覆盖字段会回退到 zh-cn）。
# ---------------------------------------------------------------------------
TEMPLATES = {
    'zh-cn': {},
    'zh-tw': {
        'announce_ammo_rack': {
            'format': u'我使用 [$shelltype_name] 對 [$d_tank] 射擊了 $burst_total 發，觸發彈藥架殉爆',
            'format_defender': u'我被[$a_tank]使用[$shelltype_name]打爆了彈藥架',
        },
        'announce_big_gun_damage': {
            'format': u'我使用 [$shelltype_name] 對 [$d_tank] {if_penetrated}造成了 $damage（$damage_roll）傷害{else_penetrated}未能擊穿{end_penetrated}，我需 $reload',
            'reload_only_format': u'我需 $reload',
        },
        'announce_black_gun': {
            'format': u'我在 $window_secs 秒內使用[$shelltype_name]在 $distance 米外命中了 $d_tank，造成了 $damage 傷害',
            'multi_format': u'我在 $window_secs 秒內使用[$shelltype_name]在 $distance 米外對 $attacker_count 人累計造成 $damage 傷害',
            'nodamage_format': u'我使用[$shelltype_name]在 $distance 米外命中了 $d_tank，未能造成傷害',
        },
        'announce_fall': {
            'format': u'我因墜落，受到了 $damage 傷害',
            'format_death': u'我因墜落陣亡',
        },
        'announce_fire_damage': {
            'format': u'我使用 [$shelltype_name] 對 [$d_tank] 點燃了油箱，造成了 $damage 額外傷害',
            'format_defender': u'我被[$a_tank]使用[$shelltype_name]點燃了油箱，累計受到$damage傷害',
        },
        'announce_incoming_damage': {
            'format': u'我在3秒內受到了 $attacker_count 個人的攻擊，累計受到了 $damage 傷害',
        },
        'announce_low_health': {
            'format': u'我血量已降至 $health_percent% 以下，剩餘 $d_health ',
            'critical_format': u'我血量已降至 $health_percent% 以下，剩餘 $d_health ',
        },
        'announce_outgoing_damage': {
            'format': u'我使用 [$shelltype_name] 對 [$d_tank] 射擊了 $burst_total 發，造成 $damage 傷害{if_burst}{else_burst}（$damage_roll）{end_burst}，我需 $reload_display',
        },
        'announce_ramming': {
            'format': u'我對 $d_tank 撞擊造成 $ram_out_damage 傷害，我因撞擊受到 $ram_in_damage 傷害',
        },
        'announce_spg': {
            'format': u'敵方火炮$a_tank命中我，炮弹方向預估來自 [$spg_dir]，{if_clip}短裝填 $shot_delay 秒 / 長裝填 $reload 秒{else_clip}對方正在裝填，約需 $reload {end_clip}.',
        },
        'announce_spg_damage': {
            'format': u'我使用 [$shelltype_name] 對 [$d_tank] {if_penetrated}造成了 $damage（$damage_roll）傷害{else_penetrated}未能擊穿{end_penetrated}，我需 {if_clip}$shot_delay / $reload{else_clip}$reload{end_clip} 秒',
            'multi_format': u'我使用 [$shelltype_name] 對 $target_count 個人，造成了總共 $damage 傷害，我需 {if_clip}$shot_delay / $reload{else_clip}$reload{end_clip}',
        },
        'incoming': {
            'format': u"<font color='#CCCCCC'><font color='#E23131'>$a_tank_short</font><tab><font color='$shelltype_color'>$shelltype_name</font>{if_goldshell}<img src='img://gui/maps/icons/library/GoldIcon-2.png' width='18' height='18' align='baseline' vspace='-4'>{end_goldshell}: <font color='#E23131'><b>$damage</b></font>{if_burst}{else_burst} $damage_roll{end_burst}<tab><img src='img://gui/maps/icons/library/timerIcon.png' width='16' height='16' align='baseline' vspace='-2'><font color='#FFFFFF'><b>{if_clip}$shot_delay / $reload{else_clip}$reload{end_clip}</b></font>{if_burst}<tab>(命中 $burst_total 發，$burst_pen_text){end_burst}</font><font color='#E23131'>【$hidden_dir】</font>",
        },
        'incoming_nodamage': {
            'format': u"<font color='#898989'><font color='#E23131'>$a_tank_short</font><tab><font color='$shelltype_color'>$shelltype_name</font>{if_goldshell}<img src='img://gui/maps/icons/library/GoldIcon-2.png' width='18' height='18' align='baseline' vspace='-4'>{end_goldshell}: <b>$shell_damage_avg</b><tab><img src='img://gui/maps/icons/library/timerIcon.png' width='16' height='16' align='baseline' vspace='-2'><font color='#FFFFFF'><b>{if_clip}$shot_delay / $reload{else_clip}$reload{end_clip}</b></font>{if_burst}<tab>(命中 $burst_total 發，$burst_pen_text){end_burst}</font><font color='#E23131'>【$hidden_dir】</font>",
        },
        'outgoing': {
            'format': u'$shelltype_name 擊中 $d_tank（剩餘 $d_health HP）並造成 <b>$damage</b>{if_burst}{else_burst} $damage_roll{end_burst} 傷害{if_hidden}（對方已脫離視野，位置約在 [$hidden_dir]）{end_hidden}',
        },
        'outgoing_nodamage': {
            'format': u'$shelltype_name 擊中 $d_tank（剩餘 $d_health HP）但未能擊穿',
        },
        'ares_heat_format': u'熱量 %.0f%%',
        'ares_reload_placeholder': u'[熱量機制]',
    },
    'en': {
        'announce_ammo_rack': {
            'format': u'I fired $burst_total shot(s) at [$d_tank] with [$shelltype_name], detonating the ammo rack',
            'format_defender': u'My ammo rack was detonated by [$a_tank] using [$shelltype_name]',
        },
        'announce_big_gun_damage': {
            'format': u'I hit [$d_tank] with [$shelltype_name] {if_penetrated}for $damage ($damage_roll) damage{else_penetrated}but failed to penetrate{end_penetrated}, reload in $reload',
            'reload_only_format': u'Reload in $reload',
        },
        'announce_black_gun': {
            'format': u'Within $window_secs s I hit $d_tank at $distance m with [$shelltype_name], dealing $damage damage',
            'multi_format': u'Within $window_secs s I dealt a total of $damage damage to $attacker_count target(s) at $distance m with [$shelltype_name]',
            'nodamage_format': u'I hit $d_tank at $distance m with [$shelltype_name] but dealt no damage',
        },
        'announce_fall': {
            'format': u'I took $damage damage from falling',
            'format_death': u'I was destroyed by falling',
        },
        'announce_fire_damage': {
            'format': u'I set [$d_tank] on fire with [$shelltype_name], dealing $damage extra damage',
            'format_defender': u'I was set on fire by [$a_tank] using [$shelltype_name], taking $damage damage total',
        },
        'announce_incoming_damage': {
            'format': u'I was hit by $attacker_count attacker(s) within 3 s, taking $damage damage total',
        },
        'announce_low_health': {
            'format': u'My HP dropped below $health_percent%, $d_health HP remaining ',
            'critical_format': u'My HP dropped below $health_percent%, $d_health HP remaining ',
        },
        'announce_outgoing_damage': {
            'format': u'I fired $burst_total shot(s) at [$d_tank] with [$shelltype_name], dealing $damage damage{if_burst}{else_burst} ($damage_roll){end_burst}, reload in $reload_display',
        },
        'announce_ramming': {
            'format': u'I rammed $d_tank for $ram_out_damage damage, taking $ram_in_damage damage from the impact',
        },
        'announce_spg': {
            'format': u'Enemy SPG $a_tank hit me, shot came from [$spg_dir], {if_clip}short reload $shot_delay s / long reload $reload s{else_clip}enemy is reloading, ~$reload {end_clip}.',
        },
        'announce_spg_damage': {
            'format': u'I hit [$d_tank] with [$shelltype_name] {if_penetrated}for $damage ($damage_roll) damage{else_penetrated}but failed to penetrate{end_penetrated}, {if_clip}$shot_delay / $reload{else_clip}$reload{end_clip} s to reload',
            'multi_format': u'I hit $target_count target(s) with [$shelltype_name], dealing $damage damage total, {if_clip}$shot_delay / $reload{else_clip}$reload{end_clip} s to reload',
        },
        'incoming': {
            'format': u"<font color='#CCCCCC'><font color='#E23131'>$a_tank_short</font><tab><font color='$shelltype_color'>$shelltype_name</font>{if_goldshell}<img src='img://gui/maps/icons/library/GoldIcon-2.png' width='18' height='18' align='baseline' vspace='-4'>{end_goldshell}: <font color='#E23131'><b>$damage</b></font>{if_burst}{else_burst} $damage_roll{end_burst}<tab><img src='img://gui/maps/icons/library/timerIcon.png' width='16' height='16' align='baseline' vspace='-2'><font color='#FFFFFF'><b>{if_clip}$shot_delay / $reload{else_clip}$reload{end_clip}</b></font>{if_burst}<tab>($burst_total hits, $burst_pen_text){end_burst}</font><font color='#E23131'>[$hidden_dir]</font>",
        },
        'incoming_nodamage': {
            'format': u"<font color='#898989'><font color='#E23131'>$a_tank_short</font><tab><font color='$shelltype_color'>$shelltype_name</font>{if_goldshell}<img src='img://gui/maps/icons/library/GoldIcon-2.png' width='18' height='18' align='baseline' vspace='-4'>{end_goldshell}: <b>$shell_damage_avg</b><tab><img src='img://gui/maps/icons/library/timerIcon.png' width='16' height='16' align='baseline' vspace='-2'><font color='#FFFFFF'><b>{if_clip}$shot_delay / $reload{else_clip}$reload{end_clip}</b></font>{if_burst}<tab>($burst_total hits, $burst_pen_text){end_burst}</font><font color='#E23131'>[$hidden_dir]</font>",
        },
        'outgoing': {
            'format': u'$shelltype_name hit $d_tank ($d_health HP remaining) and dealt <b>$damage</b>{if_burst}{else_burst} $damage_roll{end_burst} damage{if_hidden} (target is out of sight, last seen around [$hidden_dir]){end_hidden}',
        },
        'outgoing_nodamage': {
            'format': u'$shelltype_name hit $d_tank ($d_health HP remaining) but failed to penetrate',
        },
        'ares_heat_format': u'Heat %.0f%%',
        'ares_reload_placeholder': u'[Heat mechanic]',
    },
}

# 旧版本默认模板：升级后若用户配置仍是旧默认值，允许自动迁移到新默认模板
_LEGACY_TEMPLATE_DEFAULTS = {}

# 需要本地化的模板字段列表：(section, field)；section=None 表示顶层字段
_TEMPLATE_FIELDS = [
    ('announce_ammo_rack', 'format'),
    ('announce_ammo_rack', 'format_defender'),
    ('announce_big_gun_damage', 'format'),
    ('announce_big_gun_damage', 'reload_only_format'),
    ('announce_black_gun', 'format'),
    ('announce_black_gun', 'multi_format'),
    ('announce_black_gun', 'nodamage_format'),
    ('announce_fall', 'format'),
    ('announce_fall', 'format_death'),
    ('announce_fire_damage', 'format'),
    ('announce_fire_damage', 'format_defender'),
    ('announce_incoming_damage', 'format'),
    ('announce_low_health', 'format'),
    ('announce_low_health', 'critical_format'),
    ('announce_outgoing_damage', 'format'),
    ('announce_ramming', 'format'),
    ('announce_spg', 'format'),
    ('announce_spg_damage', 'format'),
    ('announce_spg_damage', 'multi_format'),
    ('incoming', 'format'),
    ('incoming_nodamage', 'format'),
    ('outgoing', 'format'),
    ('outgoing_nodamage', 'format'),
    (None, 'ares_heat_format'),
    (None, 'ares_reload_placeholder'),
]


# ---------------------------------------------------------------------------
# 语言状态
# ---------------------------------------------------------------------------
def _normalize(lang):
    if not isinstance(lang, basestring):
        return DEFAULT_LANG
    lang = lang.strip().lower()
    if lang in ('zh-cn', 'zh_cn', 'zh', 'chs', 'sc'):
        return 'zh-cn'
    if lang in ('zh-tw', 'zh_tw', 'zh-hant', 'zh_hant', 'cht', 'tc'):
        return 'zh-tw'
    if lang in ('en', 'en-us', 'en_us', 'eng'):
        return 'en'
    return lang if lang in LANG_CODES else DEFAULT_LANG


def set_language(lang):
    _current[0] = _normalize(lang)
    return _current[0]


def _lang_from_client_code(code):
    """把客户端语言代码映射为模组语言：中文按简繁区分，其余一律回退英语。"""
    if not isinstance(code, basestring):
        return 'en'
    c = code.strip().lower().replace('_', '-')
    if c.startswith('zh'):
        if ('tw' in c or 'hk' in c or 'mo' in c or
                'hant' in c or 'cht' in c or c == 'tc'):
            return 'zh-tw'
        return 'zh-cn'
    if c == 'en' or c.startswith('en-'):
        return 'en'
    return 'en'


def get_client_language_code():
    """读取客户端当前语言代码（优先 scripts/client/helpers 的公开函数）。"""
    code = None
    try:
        import helpers
        fn = getattr(helpers, 'getClientLanguage', None)
        if fn is not None:
            code = fn()
    except Exception:
        code = None
    if not code:
        try:
            import helpers
            fn = getattr(helpers, 'getLanguageCode', None)
            if fn is not None:
                code = fn()
        except Exception:
            code = None
    if code is None:
        code = u''
    try:
        if not isinstance(code, basestring):
            code = unicode(code)
    except Exception:
        code = u''
    _client_code[0] = code
    return code


def get_client_language():
    """自动语言：中文客户端用简/繁中文，英语用英文，其他语言统一英语。"""
    return _lang_from_client_code(get_client_language_code())


def tr(key, *args):
    """读取当前语言的 UI 字符串；缺失时回退 zh-cn，再缺失返回 key 本身。
    若传入位置参数且值为字符串，则执行 % 格式化。"""
    table = STRINGS.get(_current[0]) or {}
    if key not in table:
        table = STRINGS.get(DEFAULT_LANG) or {}
    val = table.get(key, key)
    if args and isinstance(val, basestring):
        try:
            return val % args
        except Exception:
            return val
    return val


# ---------------------------------------------------------------------------
# 默认配置（master = default_config.json，由 core.get_default_settings 提供）
# ---------------------------------------------------------------------------
def _master():
    # 延迟导入避免与 core 循环依赖（core 在模块顶层 import 本模块）
    from gui.mods.elk_rda import core
    return core.get_default_settings()


def _overlay_inplace(cfg, overlay):
    """把 overlay 按段覆盖到 cfg（仅两层：顶层 / section.field）。"""
    if not overlay:
        return
    for key, val in overlay.iteritems():
        if isinstance(val, dict):
            if not isinstance(cfg.get(key), dict):
                cfg[key] = {}
            cfg[key].update(val)
        else:
            cfg[key] = val


def get_localized_default(lang):
    """返回指定语言的完整默认配置：深拷贝 master + 该语言模板覆盖 + language 字段。"""
    lang = _normalize(lang)
    cfg = copy.deepcopy(_master())
    _overlay_inplace(cfg, TEMPLATES.get(lang))
    cfg['language'] = lang
    return cfg


def get_default_section(section):
    """当前语言下某配置段的默认值（master 段 + 模板覆盖），供 dispatcher 兜底。"""
    master = _master()
    base = copy.deepcopy(master.get(section) or {})
    overlay = (TEMPLATES.get(_current[0]) or {}).get(section)
    if isinstance(overlay, dict):
        base.update(overlay)
    return base


def _field_all_defaults(section, field):
    """某字段在所有语言下的默认值集合（用于判断用户是否自定义过）。"""
    vals = set()
    master = _master()
    if section is None:
        if field in master:
            vals.add(master[field])
    else:
        s = master.get(section)
        if isinstance(s, dict) and field in s:
            vals.add(s[field])
    for overlay in TEMPLATES.values():
        if not overlay:
            continue
        if section is None:
            if field in overlay:
                vals.add(overlay[field])
        else:
            s = overlay.get(section)
            if isinstance(s, dict) and field in s:
                vals.add(s[field])
    for legacy in _LEGACY_TEMPLATE_DEFAULTS.get((section, field), ()):
        vals.add(legacy)
    return vals


def _field_target(section, field, lang):
    """某字段在目标语言下应取的默认值（未覆盖则回退 master）。"""
    master = _master()
    overlay = TEMPLATES.get(lang)
    if overlay:
        if section is None:
            if field in overlay:
                return overlay[field]
        else:
            s = overlay.get(section)
            if isinstance(s, dict) and field in s:
                return s[field]
    if section is None:
        return master.get(field)
    s = master.get(section)
    return s.get(field) if isinstance(s, dict) else None


def localize_settings(settings, lang, force=False):
    """把模板字段切换为目标语言并设置当前语言，返回是否发生变更。

    force=False：只替换仍处于任一语言默认值的模板字段，用户自定义值保留。
    force=True ：无论是否用户自定义，模板字段全部重写为目标语言默认值
                 （客户端语言变化时使用，保证 JSON 里的广播语句同步切换）。
    """
    lang = _normalize(lang)
    set_language(lang)
    if not isinstance(settings, dict):
        return False
    changed = False
    for section, field in _TEMPLATE_FIELDS:
        target = _field_target(section, field, lang)
        if target is None:
            continue
        if section is None:
            cur = settings.get(field)
            if force or cur in _field_all_defaults(None, field):
                if cur != target:
                    settings[field] = target
                    changed = True
        else:
            s = settings.get(section)
            if not isinstance(s, dict):
                if not force:
                    continue
                s = {}
                settings[section] = s
            cur = s.get(field)
            if force or cur in _field_all_defaults(section, field):
                if cur != target:
                    s[field] = target
                    changed = True
    return changed
