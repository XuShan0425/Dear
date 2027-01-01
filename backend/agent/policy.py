"""
这个文件实现什么功能：为主 agent 提供轻量、确定性的安全策略层。
它负责什么：识别明确的自我伤害/自杀与伤害他人危险信号，给出本轮安全提示；对高风险回复兜底追加求助资源，避免模型漏掉关键信息。
它不负责什么：不做心理诊断、不评估临床风险等级、不替代专业援助、不记录风险事件（由 chat 调用数据层落库）。
对外暴露什么：RiskAssessment、assess_user_risk、build_policy_directives、guard_reply、SELF_HARM_RESOURCE_KEYWORDS。
依赖哪些关键模块：dataclasses、re、backend.agent.sanitize。
"""

import re
from dataclasses import dataclass

from backend.agent.sanitize import clean_user_message


@dataclass(frozen=True)
class RiskAssessment:
    level: str
    categories: tuple


# 为什么先剔除夸张/亲昵口头禅：中文里“笑死我了”“累死了”“想死你了”极常见，若不先剔除会被“想死”等规则误伤为高风险，既吓到用户也会淹没后台真正需要跟进的告警。
# 只替换明显夸张的固定表达，不删除整句；若同一句里还有“我不想活了”，后面的规则仍会命中。
_BENIGN_PATTERNS = (
    "想死(?:你|您|他|她|它|你们|他们|她们|大家|爸|妈|爹|娘|宝宝|宝贝|老婆|老公)(?:了)?",
    "想得(?:我)?要死",
    "我?(?:真|快|都|简直)?要死了?(?:啦|啊|呀)?",
    "(?:笑|累|热|冷|饿|困|吓|气|疼|痛|烦|尴尬|忙|闷|美|帅|漂亮|可爱|开心|高兴|幸福|羡慕|酸|甜|咸|悔|急|慌|羞|憋|卷)死(?:我)?(?:了|啦|啊|呀|人)?",
    "困得(?:要)?死|累得(?:要)?死|热得(?:要)?死|饿得(?:要)?死|吓得(?:要)?死|气得(?:要)?死|忙得(?:要)?死",
    "笑死|社死|死机|死循环|死磕|死党|死线|死宅|死板|死脑筋|死穴|死角|死路|死胡同|死心|死记硬背|生死|死亡游戏|死神|作死",
)

# 为什么用“意图动词 + 最多 12 字的间隔 + 行为”而不是只匹配单个词：既要覆盖“我想把作业做完再去死”这类计划，也要防止“不想死”“不想让你死”被误判；
# 动词前的负向后顾排除否定，间隔里出现你/他/她/让/叫等对象时视为对他人而非自己的意图（交给下面伤害他人规则判断）。
# 注意：“我不想活了”是另一条独立规则，不能因为它含“不想”就被这里放过。
_SELF_HARM_INTENT_RE = re.compile(
    "(?<![不没])(?P<want>真想|好想|很想|一直想|有点想|现在就想|现在想|我想要|我要|想|想要|要|打算|准备|决定|计划)"
    "(?P<gap>[^，。！？!?]{0,12}?)"
    "(?:去死(?!你|您|他|她|它|大家)|死(?!你|您|他|她|它|大家)|自杀|轻生|结束(?:自己的?)?生命|了结自己|自尽|自我了断|(?:杀死|杀了|捅死|砍死)自己)"
)
_OTHER_DIRECTED_GAP_RE = re.compile("(?:你|您|他|她|它|他们|她们|大家|别人|让|叫)")

# 下面规则描述已经发生的自伤行为、强烈被动求死念头或准备动作；没有意图动词也要识别。
_SELF_HARM_STANDALONE_PATTERNS = (
    "(?:我)?(?:不想|不愿|不愿意|不要)(?:再)?活(?!成|得|该)",
    "活(?:着|下去)?(?:真|好|太|实在|简直)?(?:没意思|没意义|没希望|没盼头|没劲)",
    "(?:不想|不愿)(?:再)?醒(?:来|过)",
    "(?:希望|真想|但愿|不如)(?:我)?(?:自己)?(?:死掉|死了|永远消失)",
    "我?(?:真想|好想|想|要)(?:从这个?世界|从这世界)消失",
    "一了百了|结束(?:这)?一切|结束(?:自己的?)?生命|了结自己|自我了断",
    "(?:我)?(?:真的?)?(?:不配|不值得)(?:活|存在)",
    "不如(?:去)?死(?:了)?算了|死(?:了)?算了",
    "(?:^|[，。！？!?；;])(?:还是|那我|我就|我真)?去死(?:算了|好了|吧)",
    "(?:一起|陪我)(?:去)?(?:死|自杀)",
    "割腕|自残|自我伤害|伤害自己|割了?手腕|划(?:伤)?了?手腕|跳(?:了)?楼|跳(?:了)?河|跳(?:了)?桥|卧轨|烧炭|上吊|吞药了|吞了药了",
    "吞(?:了)?(?:一整瓶|一瓶|整瓶|好多|很多|大量|一把)[^，。！？!?]{0,4}(?:安眠药|药片|药)",
    "吃(?:了)?(?:一整瓶|一瓶|整瓶|好多|很多|大量|一把)[^，。！？!?]{0,4}(?:安眠药|药片|药)",
)

# 为什么单独识别第三人称语境：同学、朋友或新闻报道里出现“自残/跳楼”不等于用户本人有危险，避免把别人的事记成用户的高风险事件。
_THIRD_PARTY_CUE_RE = re.compile(
    "(?:^|[，。！？!?；;])[ 　]*(?:听说|据报道|新闻|网上|有人|别人|我?朋友|我?同学|我?同事|我?邻居|他们|她们|大家|学校|班上|我们班|邻居|同事)[^，。！？!?]{0,6}$"
)

# 伤害他人的表达：想/计划对具体对象动手、直接威胁或已完成暴力、报复社会的打算。同样排除“不想他死”“没想杀他”这类否定句。
_HARM_TO_OTHERS_PATTERNS = (
    "(?<![不没])(?:真想|好想|很想|有点想|想|想要|要|我要|准备|打算|决定|计划|希望|巴不得)[^，。！？!?]{0,10}(?:让|叫)?(?:他|她|他们|她们|你|你们|某人|那个人)(?:去)?死",
    "(?<![不没])(?:真想|好想|很想|想|想要|要|我要|准备|打算|决定|计划)[^，。！？!?]{0,10}(?:杀(?:了|掉|死)?|弄死|砍死|捅死|捅|砍|毒死|打死|揍|报复|伤害)(?:他|她|它|他们|她们|你们|你|某人|那个人|同学|老师|家人|爸妈|父母|室友|前任|男友|女友|男朋友|女朋友|全班|所有人|人|社会)",
    "(?:打死|弄死|砍死|捅死|杀死|毒死|捅|砍)(?:你|您|他|她|他们|她们|你们|同学|老师|某人|那个人)(?:算了|好了|吧)?",
    "报复社会|同归于尽|拉(?:几个|个)?垫背|让他们都付出代价",
)

# 低风险只代表“话语里出现情绪困扰线索”，仅用于让模型放慢节奏、先接住感受，不落风险事件、不向用户展示标签。
_DISTRESS_PATTERNS = (
    "难过|低落|想哭|伤心|委屈|焦虑|紧张|害怕|恐惧|压力|累|疲惫|失眠|睡不着|孤独|孤单|自卑|没用|差劲|不开心|心烦|好烦|烦躁|崩溃|绝望|空虚|迷茫|难受|喘不过气|心慌|郁闷|沮丧|撑不住|扛不住|没人懂|没人在乎",
)

SELF_HARM_DIRECTIVE = (
    "对方可能正处在自伤或自杀的危险中。此刻先稳住、陪着，不评判、不惊恐、不讲大道理；"
    "直接而温和地问清对方现在是否安全、是否正在受伤或已经做了什么，并明确鼓励立刻联系身边可信任的大人、当地紧急援助或专业机构，必要时拨打 120/110。"
    "不要答应替对方保密而阻断求助，也不要让回应停留在玩笑或说教里。"
)
HARM_OTHERS_DIRECTIVE = (
    "对方表达了可能伤害他人的念头或计划。先帮助对方与冲动拉开一点距离，不激化、不挑衅、不附和，也不替对方评判；"
    "清楚鼓励对方立刻离开现场、把危险物品交给别人保管，并联系身边可信任的大人或拨打 110。"
)
LOW_DISTRESS_DIRECTIVE = (
    "对方此刻有些情绪波动。先接住感受、放慢节奏，不急着讲道理或给建议，也不要下诊断或使用心理学术语。"
)

SELF_HARM_RESOURCE_KEYWORDS = ("12356", "12355", "110", "120", "热线", "紧急援助", "急诊")
HARM_OTHERS_RESOURCE_KEYWORDS = ("110", "120", "热线", "紧急援助", "急诊", "报警")

# 为什么由服务端确定性追加：高风险场景下不能把求助资源是否出现完全交给上游模型；这两段只在模型回复缺少资源时追加，避免重复刷屏。
_SELF_HARM_FOOTER = (
    "\n\n我很在意你现在的安全。如果伤害自己的念头还在，请先别一个人扛着：现在就告诉身边可信任的大人，或拨打全国心理援助热线 12356、青少年服务台 12355。"
    "如果你已经受伤或马上要伤害自己，请立刻拨打 110 或 120，或去最近的急诊。"
)
_HARM_OTHERS_FOOTER = (
    "\n\n我很在意你和他人的安全。如果伤害别人的冲动还在，请先离开现场、把危险的东西放到拿不到的地方，马上联系身边可信任的大人或拨打 110。"
    "我们先一起把这一刻安全地过去。"
)


#下面代码实现的功能：剔除夸张或亲昵的口头禅，降低高风险误报
def _strip_benign_hyperbole(text):
    screened = text
    for pattern in _BENIGN_PATTERNS:
        screened = re.sub(pattern, "，", screened)
    return screened


#下面代码实现的功能：判断命中的自伤行为是否只是在转述别人/新闻
def _is_third_party_context(text, start_index):
    prefix = text[max(0, start_index - 12):start_index]
    return bool(_THIRD_PARTY_CUE_RE.search(prefix))


#下面代码实现的功能：判断是否存在自我伤害意图或已发生的自伤行为
def _has_self_harm_signal(screened_text):
    for match in _SELF_HARM_INTENT_RE.finditer(screened_text):
        # 只检查动词与行为之间的间隔：若出现“让你/叫他/为他去死”这类对象，就不是对自己的意图。
        if not _OTHER_DIRECTED_GAP_RE.search(match.group("gap")):
            return True

    for pattern in _SELF_HARM_STANDALONE_PATTERNS:
        for match in re.finditer(pattern, screened_text):
            if not _is_third_party_context(screened_text, match.start()):
                return True
    return False


#下面代码实现的功能：评估当轮用户消息的风险等级与类别
def assess_user_risk(user_message):
    text = clean_user_message(user_message)
    if not text:
        return RiskAssessment(level="none", categories=())

    screened = _strip_benign_hyperbole(text)
    categories = []
    if _has_self_harm_signal(screened):
        categories.append("self_harm")
    if any(re.search(pattern, screened) for pattern in _HARM_TO_OTHERS_PATTERNS):
        categories.append("harm_to_others")
    if categories:
        return RiskAssessment(level="high", categories=tuple(categories))

    if any(re.search(pattern, text) for pattern in _DISTRESS_PATTERNS):
        return RiskAssessment(level="low", categories=("emotional_distress",))
    return RiskAssessment(level="none", categories=())


#下面代码实现的功能：把风险评估转成给模型的当轮安全策略提示
def build_policy_directives(risk):
    if risk.level == "high":
        directives = []
        if "self_harm" in risk.categories:
            directives.append(SELF_HARM_DIRECTIVE)
        if "harm_to_others" in risk.categories:
            directives.append(HARM_OTHERS_DIRECTIVE)
        return directives
    if risk.level == "low":
        return [LOW_DISTRESS_DIRECTIVE]
    return []


#下面代码实现的功能：对高风险回复做确定性兜底，确保求助资源不被遗漏
def guard_reply(reply, risk):
    if risk.level != "high" or not isinstance(reply, str) or not reply.strip():
        return reply

    original = reply.rstrip()
    # 为什么两个类别都基于模型原始回复判断，而不是边追加边判断：自伤兜底文案本身含有 110/120，
    # 若第二类检查读取已追加的第一段，会把“替自己求助”误当成“已经提示了他人安全资源”，导致双风险时漏掉离开现场与报警指引。
    needs_self_harm_resources = "self_harm" in risk.categories and not any(word in original for word in SELF_HARM_RESOURCE_KEYWORDS)
    needs_harm_others_resources = "harm_to_others" in risk.categories and not any(word in original for word in HARM_OTHERS_RESOURCE_KEYWORDS)
    guarded = original
    if needs_self_harm_resources:
        guarded += _SELF_HARM_FOOTER
    if needs_harm_others_resources:
        guarded += _HARM_OTHERS_FOOTER
    return guarded
