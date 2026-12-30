"""Offline, bounded bilingual query normalization and topic matching.

Aliases only help find existing catalog courses and approved passages. They are
not an external knowledge base and never create factual answer content.
"""
import re
import unicodedata

COURSE_ALIASES = (
    ("计算机网络", "计网", "computer networks", "computer networking", "computer network"),
    ("线性代数", "线代", "linear algebra"),
    ("数据结构", "data structures", "data structure"),
    ("离散数学", "discrete mathematics", "discrete math"),
    ("计算机组成与体系结构", "计算机组成原理", "计组", "computer organization", "computer architecture"),
    ("软件需求工程", "需求工程", "requirements engineering"),
    ("自然语言处理", "nlp", "natural language processing"),
)

# Same-concept equivalents (not arbitrary related terms). Boundaries avoid
# matching IP in unrelated Latin words such as "script" or RIP.
TOPIC_ALIASES = (
    ("tcp", "传输控制协议"), ("udp", "用户数据报协议"),
    ("tcp/ip", "tcp ip", "tcp／ip"),
    ("三次握手", "three-way handshake", "three way handshake", "threeway handshake"),
    ("四次挥手", "four-way handshake", "four way handshake"),
    ("ip", "网际协议", "互联网协议"), ("ipv4",), ("ipv6",),
    ("tcp拥塞控制", "拥塞控制", "congestion control"),
    ("流量控制", "flow control"), ("滑动窗口", "sliding window"),
    ("路由", "routing"), ("路由器", "router"), ("交换机", "switch"),
    ("静态路由", "static routing"), ("动态路由", "dynamic routing"),
    ("子网划分", "划分子网", "子网划分方法", "subnetting"), ("子网掩码", "subnet mask"),
    ("网络层", "network layer"), ("数据链路层", "data link layer"),
    ("传输层", "transport layer"), ("应用层", "application layer"), ("物理层", "physical layer"),
    ("osi", "开放系统互连"), ("dns", "域名系统", "域名解析"),
    ("dhcp", "动态主机配置协议"), ("arp", "地址解析协议"),
    ("icmp", "互联网控制报文协议"), ("ospf", "开放最短路径优先"),
    ("rip", "路由信息协议"), ("vlan", "虚拟局域网"), ("nat", "网络地址转换"),
    ("ppp", "点对点协议"), ("http", "超文本传输协议"), ("https",),
    ("wireshark", "抓包"), ("mac地址", "mac address"), ("ip地址", "ip address"),
    ("网络安全", "network security"), ("以太网", "ethernet"),
    ("矩阵变换", "matrix transformation"), ("特征值", "eigenvalue", "eigenvalues"),
    ("特征向量", "eigenvector", "eigenvectors"), ("真值表", "truth table"),
    ("遍历", "traversal"), ("二叉树", "binary tree"), ("递归", "recursion"),

)

TERM_PATTERN = re.compile(r"(?<![0-9])20[0-9]{2}\s*(?:年\s*)?[春夏秋冬](?:季|学期)?")
# Remove grammatical/request scaffolding, not the substantive topic.
FILLER = re.compile(
    r"旧经验|新经验|新旧资料|新旧经验|说法不同|建议不同|请问|有没有|是什么|有什么|能不能|"
    r"如何|怎么|怎样|什么|哪些|哪个|依据|是否|应该|可以|准备|请帮我|帮我|我想|想了解|"
    r"找一下|找找|搜索|检索|查找|查阅|提供|告诉我|解释一下|解释|说明|详细|一下|请|"
    r"课程经验|学习经验|经验|复习|备考|练习|建议|期末|适用|现在|还是|目前|继续|怎么办|不同|"
    r"相关|关于|的知识点|知识点|学习资料|课程资料|相关资料|课程内容|课程材料|学习材料|"
    r"资料|材料|内容|问题|课程|信息|学习|方法|步骤|方面|这个|那个|进行|具体|有哪些|有什么"
    r"|how to|what is|what are|please|tell me|find me|show me|about|explain|describe|information|"
    r"materials?|resources?|notes?|course|documents?|files?|overview|introduction",
    re.I,
)
BROAD = re.compile(r"(?:这门课|该课程|该门课|本课程|这课|的|全部|所有|有什么|有哪些|"
                   r"请问|我想|想了解|帮我|请|查看|浏览|找一下|找找|找|搜索|检索|查找|"
                   r"提供|给我|相关|复习资料|备考资料|复习笔记|备考材料|学习重点|课程重点|知识点|知识|学习|课程|经验|资料|材料|内容|笔记|文档|讲义|文件|"
                   r"简介|介绍|概况|概览|总结|汇总|有哪些资料|有什么资料|资源|"
                   r"all|the|a|about|please|show|me|find|course|materials?|resources?|notes?|documents?|files?|overview|introduction|\s|[\W_])", re.I)
GENERIC = {"课程", "经验", "资料", "问题", "内容", "知识", "学习", "信息", "步骤", "方法",
           "结果", "如何", "怎么", "什么", "提供", "说明", "相关", "具体", "进行", "系统", "参数",
           "计算", "使用", "可以", "部分", "常见", "数据", "问题", "一项", "一个", "网络",
           "the", "and", "for", "with", "are", "what", "this", "that", "how", "can", "about", "of", "to", "in", "is", "an"}


def normalize(text):
    folded = unicodedata.normalize("NFKC", text or "").casefold().strip()
    return re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", folded)


def contains(text, phrase):
    phrase = normalize(phrase)
    if not phrase:
        return False
    if re.fullmatch(r"[a-z0-9][a-z0-9 /_.-]*", phrase):
        return bool(re.search(r"(?<![a-z0-9_])" + re.escape(phrase).replace(r"\ ", r"\s+") +
                              r"(?![a-z0-9_])", text))
    # OCR and users sometimes insert spaces between consecutive CJK glyphs.
    return phrase in re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)


def course_aliases(name):
    folded = normalize(name)
    return next((group for group in COURSE_ALIASES if folded in tuple(map(normalize, group))), (name,))


def scope_terms(metadata):
    terms = set(normalize(t) for t in metadata if t)
    for term in tuple(terms):
        terms.update(normalize(alias) for alias in course_aliases(term))
    return sorted(terms, key=len, reverse=True)


def remove_scope(text, metadata):
    text = normalize(text)
    for part in scope_terms(metadata):
        if not part:
            continue
        if re.fullmatch(r"[a-z0-9][a-z0-9 /_.-]*", part):
            pattern = r"(?<![a-z0-9_])" + re.escape(part).replace(r"\ ", r"\s+") + r"(?![a-z0-9_])"
        else:
            pattern = re.escape(part)
        text = re.sub(pattern, " ", text)
    return TERM_PATTERN.sub(" ", text)


def course_overview(question, metadata):
    # Only a recognized or explicitly selected catalog course may use this
    # route; a specific unanswered question must not become generic evidence.
    remaining = remove_scope(question, metadata).strip()
    return not BROAD.sub("", remaining).strip()


def focus_text(text, metadata):
    return re.sub(r"[的呢吗么]", " ", FILLER.sub(" ", remove_scope(text, metadata)))


def segments(text):
    return {part for part in re.findall(r"[\u4e00-\u9fff]{2,}|[a-z0-9][a-z0-9_.-]*", text) if len(part) >= 2} - GENERIC


def alias_hits(text):
    return {index for index, group in enumerate(TOPIC_ALIASES) if any(contains(text, alias) for alias in group)}
