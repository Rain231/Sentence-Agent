# -*- coding: utf-8 -*-
"""继续构建：grammar / dialogues / difficult，并生成报告。"""
import json, os

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
SRC = "口语.docx"

def save(name, obj):
    path = os.path.join(DATA, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    print(f"写入 {name}: {len(obj['items'])} 条")

# ================= Grammar =================
grammar = {"meta": {"category": "Grammar", "source_document": SRC, "total": 0}, "items": []}
def G(uid, title, zh, chapter="", detail="", example="", note="", status="未评估"):
    return {"id": uid, "title": title, "chinese": zh, "chapter": chapter,
            "detail": detail, "example": example, "note": note,
            "source": SRC, "mastery": status}

g = [
    G("G001", "want to do sth.", "想要做某事", "语法结构",
       "want 是及物动词，意思是“想要”，后面接 to do 不定式，用 to 标记，后面接动词原形。",
       "I want to reserve a room.", "want sth. 表示想要某物"),
    G("G002", "like to do sth.", "喜欢做某事", "语法结构",
       "like 后接 to do，表示喜欢做某事（主语为第三人称单数时 like 加 s）。",
       "She likes to dance with her grandma."),
    G("G003", "let sb. do sth.", "让某人做某事", "语法结构",
       "let 是使役动词，意思是“让、使动”，后面跟动词原形（do），不加 to。",
       "They don't let me change my room.",
       "与 want 对比：want 后要 to 搭桥，let 后直接跟原形"),
    G("G004", "一般过去时", "描述过去发生的动作或状态", "过去式",
       "be 动词过去式 was/were；规则动词加 -ed。询问过去用 Was/Were/Did 开头。",
       "We were young. / Was your job boring?",
       "原文“过去式”章节包含 were/was 的大量例句"),
    G("G005", "日期表达", "表达日期和时间的介词用法", "日期表达",
       "具体到某一天前用 on（on January fifth）；具体到哪一年、哪一月用 in（in 1958, in November）；星期前面用 on（on Wednesday）；地点前用 in（in Miami）。",
       "Ben was born on January fifth. / Were both of your parents born in 1958?"),
    G("G006", "特殊疑问句", "用疑问词提问", "疑问句",
       "How much / How / What time / Who / When / Do / Did / Is / Are 等引导的疑问句。",
       "How much does this book cost? / What time do you usually go home?"),
    G("G007", "名词性物主代词", "表示“某人的东西”", "名词性物主代词",
       "mine / yours / his / hers / ours / theirs 可单独使用，后不接名词。",
       "The sweater on the left is mine."),
    G("G008", "定语从句", "用 who/which/that/when/why 修饰名词", "定语从句",
       "who 指人，which 指物，when 指时间，why 指原因。",
       "I know his fiancée, who is a famous singer."),
    G("G009", "现在完成时", "表示过去发生持续到现在的动作", "现在完成时",
       "have/has + 过去分词。",
       "They've been together for five years."),
    G("G010", "反义疑问句", "陈述句后加简短反问", "反义疑问句",
       "陈述部分肯定则反问否定，陈述否定则反问肯定。",
       "We weren't in a good mood, were we? / Her cake is amazing, isn't it?"),
    G("G011", "a little / a few / little / few", "数量限定词", "表达对食物的看法",
       "a little + 不可数名词（有一点，肯定）；a few + 可数名词（有几个，肯定）；little/few 不带 a，表示几乎没有（否定）。",
       "We have a little tuna. / There are a few tomatoes.",
       "记法：带 a 是“还有点货”，不带 a 是“快没货了”"),
    G("G012", "smell / taste 后接形容词", "感官系动词用法", "点外卖口味过敏",
       "smell、taste 是系动词，后面跟形容词（结论），不跟副词。",
       "This salad smells terrible. / Their chocolate ice cream tastes great."),
    G("G013", "Doing A is more expensive than doing B", "动名词作主语的比较级", "表达对食物的看法",
       "动名词短语作主语，用比较级结构 more ... than ...。",
       "Ordering delivery is more expensive than cooking."),
    G("G014", "形容词与副词的区别", "well 与 good 的用法", "点外卖口味过敏",
       "well 是副词，修饰动作（bakes well）；good 是形容词，放在系动词后描述主语（tastes good）。",
       "My mom bakes well. / The pies she makes taste good."),
    G("G015", "宾语从句", "动词后接从句", "宾语从句",
       "tell/show/know 等动词后可接 wh- 引导的宾语从句。",
       "Tell us why you are there."),
]

grammar["items"] = g
grammar["meta"]["total"] = len(g)
save("grammar.json", grammar)

# ================= Dialogues =================
dialogues = {"meta": {"category": "Dialogues", "source_document": SRC, "total": 0}, "items": []}
def D(uid, title, zh, chapter="", turns=None, note="", status="未评估"):
    return {"id": uid, "title": title, "chinese": zh, "chapter": chapter,
            "turns": turns or [], "note": note, "source": SRC, "mastery": status}

d = [
    D("D001", "酒店入住情景对话", "办理酒店入住手续并整理行李", "办理酒店入住",
      turns=[
          {"speaker": "我", "en": "Hello, I'd like to reserve a room for two nights.", "zh": "你好，我想订一间房住两晚。"},
          {"speaker": "前台", "en": "May I have your name, please?", "zh": "请问您贵姓？"},
          {"speaker": "我", "en": "My name is [你的名字].", "zh": "我叫……"},
          {"speaker": "前台", "en": "Let me check... I'm sorry, your name isn't on the hotel guest list. Did you reserve a room?", "zh": "让我查一下……抱歉，您的名字不在住客名单上，您订房了吗？"},
          {"speaker": "我", "en": "I want to reserve a room, but the hotel doesn't let guests reserve rooms online. Can I book now?", "zh": "我想订房，但酒店不让客人在线订，现在能订吗？"},
          {"speaker": "前台", "en": "May I see your driver's license?", "zh": "能看下您的驾照吗？"},
          {"speaker": "我", "en": "Sure. Here you are.", "zh": "当然，给您。"},
          {"speaker": "前台", "en": "Good job. Your room is on the fifth floor.", "zh": "好了，您的房间在五楼。"},
          {"speaker": "我", "en": "Wow, this hotel room is nice. It even has a little fridge full of drinks.", "zh": "哇，这房间不错，还有个小冰箱装满饮料。"},
          {"speaker": "我", "en": "They probably cost extra. I'll ask the staff at the front desk.", "zh": "这些多半要另外收费，我去问前台。"},
          {"speaker": "我", "en": "I spent extra for a bigger room.", "zh": "我为更大的房间多花了钱。"},
          {"speaker": "朋友", "en": "Have you unpacked yet?", "zh": "你开箱了吗？"},
          {"speaker": "我", "en": "No, I haven't unpacked my suitcase yet.", "zh": "还没，我还没把行李箱打开。"},
          {"speaker": "我", "en": "I unpacked my bags, but I can't find my hat. Did I forget it?", "zh": "行李拿出来了，可找不到帽子，是不是忘带了？"},
          {"speaker": "朋友", "en": "Did they let you use the gym?", "zh": "他们让你用健身房了吗？"},
          {"speaker": "我", "en": "Yes, they did. It's free for guests.", "zh": "让了，住客免费。"},
          {"speaker": "我", "en": "No, they don't let me use it. I have to pay extra.", "zh": "不让用，得另外花钱。"},
          {"speaker": "我", "en": "Excuse me, I'd like to change my room.", "zh": "你好，我想换房间。"},
          {"speaker": "前台", "en": "I'm sorry, we can't let you change your room tonight.", "zh": "抱歉，今晚不能让您换房。"},
          {"speaker": "我", "en": "OK. I hope they will let us stay until noon.", "zh": "好吧，希望他们能让我们留到中午。"},
          {"speaker": "朋友", "en": "Are you going to do laundry?", "zh": "你要去洗衣服吗？"},
          {"speaker": "我", "en": "No. I only brought one shirt and one pair of pants. If I do laundry, I'll have nothing to wear while I wait.", "zh": "不洗，我就带了一件衬衫一条裤子，洗了就没衣服穿，只能干等。"},
          {"speaker": "我", "en": "I just called some friends.", "zh": "我刚给几个朋友打了电话。"},
          {"speaker": "我", "en": "We weren't in a good mood, were we?", "zh": "我们当时心情不好，是吧？"},
          {"speaker": "我", "en": "Her cake is amazing, isn't it?", "zh": "她的蛋糕超棒，不是吗？"},
          {"speaker": "我", "en": "I'm very excited to eat this burger. I haven't had a good meal today. Can you pass me the mustard, please?", "zh": "我超想吃这汉堡，今天没吃上一顿好的，能递我芥末酱吗？"},
          {"speaker": "朋友", "en": "Sure. Here you are. Good job!", "zh": "当然，给你。干得好！"},
      ],
      note="完整酒店入住情景对话，涵盖订房、办入住、进房间、开箱、健身房、换房、洗衣、打电话、吃饭 9 个环节"),
    D("D002", "坐公交情景对话", "观光时的交通安排（父子坐公交）", "观光交通用餐",
      turns=[
          {"speaker": "我(父)", "en": "OK buddy, we are taking the bus today. This is going to be an adventure.", "zh": "好嘞伙计，我们今天坐公交车。这会是一次冒险。"},
          {"speaker": "儿子", "en": "Dad, it's just a bus.", "zh": "爸，不就是辆公交车嘛。"},
          {"speaker": "我(父)", "en": "I haven't taken public transportation in like 10 years. Do they still take cash?", "zh": "我大概 10 年没坐过公共交通了。他们还收现金吗？"},
          {"speaker": "儿子", "en": "You can pay the fare with your phone now.", "zh": "你现在可以用手机付车费了。"},
          {"speaker": "我(父)", "en": "With my phone? How?", "zh": "用我手机？怎么付？"},
          {"speaker": "儿子", "en": "Here, let me do it. I have the app.", "zh": "来，我来弄。我有这个 app。"},
          {"speaker": "我(父)", "en": "You have a bus app? Why do you have a bus app?", "zh": "你有公交 app？你为什么会有公交 app？"},
          {"speaker": "儿子", "en": "I like to be prepared.", "zh": "我喜欢有备无患。"},
          {"speaker": "乘客", "en": "Sir, those seats are for seniors and people with disabilities.", "zh": "先生，那些座位是给老人和残疾人的。"},
          {"speaker": "我(父)", "en": "Oh, sorry, sorry.", "zh": "哦，抱歉，抱歉。"},
          {"speaker": "儿子", "en": "Over here, dad.", "zh": "爸，这边。"},
          {"speaker": "我(父)", "en": "How do you know where to sit?", "zh": "你怎么知道该坐哪？"},
          {"speaker": "儿子", "en": "It's not complicated.", "zh": "这又不复杂。"},
          {"speaker": "我(父)", "en": "You seem really comfortable on this bus, junior. Like, really comfortable.", "zh": "小子，你在公交车上看起来真的很自在。真的超自在。"},
          {"speaker": "儿子", "en": "I just pay attention.", "zh": "我只是用心留意。"},
          {"speaker": "我(父)", "en": "Junior, does that candy store owner know you?", "zh": "小子，那家糖果店老板认识你吗？"},
          {"speaker": "儿子", "en": "Oh, maybe.", "zh": "哦，也许吧。"},
          {"speaker": "我(父)", "en": "Have you been taking the bus by yourself to buy candy?", "zh": "你一直自己坐公交去买糖吗？"},
          {"speaker": "儿子", "en": "Dad, you should be proud. I always pay the fine. I never read for free.", "zh": "爸，你应该为我骄傲。我一直付罚款，从不白看。"},
      ],
      note="父子二人第一次坐公交的场景，含手机付车费、让座等日常表达"),
    D("D003", "点外卖情景对话", "晚饭时间冰箱快空，讨论点外卖", "表达对食物的看法",
      turns=[
          {"speaker": "我", "en": "I'm so hungry. What should we have for dinner?", "zh": "我好饿，我们晚饭吃什么？"},
          {"speaker": "朋友", "en": "Let me check the fridge. There are a few containers of food, but I think they are all old.", "zh": "我看看冰箱。里面有几盒吃的，但我看都放久了。"},
          {"speaker": "我", "en": "Yeah, this one smells bad. How long has the chicken been in that container?", "zh": "是啊，这盒都臭了。那鸡肉在盒子里放了多久了？"},
          {"speaker": "朋友", "en": "A few days, I think. It smells terrible in the fridge — cover your nose.", "zh": "有几天了吧。冰箱里好难闻，你捂住鼻子。"},
          {"speaker": "我", "en": "Ugh, and this salad smells terrible. Don't eat it.", "zh": "呃，这沙拉也难闻死了，别吃。"},
          {"speaker": "朋友", "en": "Don't worry, I won't. Let me see what's still good.", "zh": "放心，我才不吃。我看看还有什么能吃的。"},
          {"speaker": "朋友", "en": "We have a little tuna for the salad, and there are a few tomatoes too. We also have a few eggs.", "zh": "还有点金枪鱼能拌沙拉，也有几个番茄，还有几个鸡蛋。"},
          {"speaker": "我", "en": "That's not much of a dinner. Anything else?", "zh": "那也不够当一顿晚饭啊，还有别的吗？"},
          {"speaker": "朋友", "en": "There isn't much sugar in the container, but there are many cookies. And there's the strawberry cake — but that's dessert, not dinner.", "zh": "盒子里糖不多了，不过饼干挺多。还有草莓蛋糕——可那是甜点，不是晚饭。"},
          {"speaker": "我", "en": "Right. So we have no fish except tuna, and only a few old potatoes. I have an idea — let's order delivery.", "zh": "对。我们除了金枪鱼没别的鱼了，只剩几个老土豆。我有个主意——点外卖吧。"},
          {"speaker": "朋友", "en": "Good idea. If we order delivery, when will the food arrive?", "zh": "好主意。点外卖的话，什么时候能送到？"},
          {"speaker": "我", "en": "Food delivery usually takes 30 or 40 minutes.", "zh": "外卖一般要三四十分钟。"},
          {"speaker": "朋友", "en": "That's okay. Ordering delivery is more expensive than cooking, but I'm too hungry to cook.", "zh": "行吧。点外卖是比做饭贵，可我饿得没力气做饭了。"},
          {"speaker": "我", "en": "Me too. What do you want to order?", "zh": "我也是。你想点什么？"},
          {"speaker": "朋友", "en": "Their chocolate ice cream tastes great. Let's get some for dessert.", "zh": "他们家的巧克力冰淇淋特别好吃，点一份当甜点吧。"},
          {"speaker": "我", "en": "Sure. What payment method do you prefer — cash or credit card?", "zh": "行。你更喜欢哪种付款方式，现金还是信用卡？"},
          {"speaker": "朋友", "en": "Credit card, please.", "zh": "信用卡吧。"},
          {"speaker": "我", "en": "Okay, I'll pay this time. Oh, and we only have a few hot dogs and some strawberries for snacks.", "zh": "好，这次我付。对了，我们当零食的只剩几个热狗和一点草莓了。"},
          {"speaker": "朋友", "en": "I don't want the large strawberry. I don't even like fruit.", "zh": "我不要那个大草莓，我其实不喜欢水果。"},
          {"speaker": "我", "en": "Really? Then I'll have it. By the way, I saw some cans of tuna at the store — they're full of tuna and they are so cheap.", "zh": "真的？那归我了。对了，我在商店看到些金枪鱼罐头，装得满满的，还超便宜。"},
          {"speaker": "朋友", "en": "Do we need so many cans of tuna? We don't have much time now. Can we buy them later?", "zh": "我们要买那么多金枪鱼罐头吗？现在没时间了，能不能回头再买？"},
          {"speaker": "我", "en": "Sure, we can get them later. For now, let's just wait for the food.", "zh": "行，回头再买。现在先等外卖吧。"},
      ],
      note="两个人在家、晚饭时间、冰箱快空的完整对话，重点练习 a little/a few、smell/taste、比较级"),
]

dialogues["items"] = d
dialogues["meta"]["total"] = len(d)
save("dialogues.json", dialogues)

# ================= Difficult =================
difficult = {"meta": {"category": "Difficult", "source_document": SRC, "total": 0}, "items": []}
def F(uid, title, zh, chapter="", issue="", suggestion="", reason="", original="", status="待确认"):
    return {"id": uid, "title": title, "chinese": zh, "chapter": chapter,
            "issue": issue, "suggestion": suggestion, "reason": reason,
            "original": original, "source": SRC, "mastery": status}

f = [
    F("F001", "want to do vs. let sb. do", "want 与 let 后面接动词的区别", "语法结构",
       "用户明确标注“不理解或不会使用”的重点表达",
       "want 后接 to do 不定式；let 后接动词原形 do",
       "want 是及物动词需 to 标记；let 是使役动词直接跟原形",
       "Want 是及物动词……后面接动词。而 let 是使役动词……后面应该是可以跟 do 的。"),
    F("F002", "a little / a few / little / few 辨析", "数量词的细微差别", "表达对食物的看法",
       "容易混淆，用户用表格整理对照",
       "带 a 表示“有一点/几个”（肯定）；不带 a 表示“几乎没有”（否定）；little 接不可数，few 接可数",
       "四个词含义相近但肯定/否定、可数/不可数两个维度都要区分",
       "A little 形容不可数名词，a few 形容可数名词……带上 a 就是有一点点"),
    F("F003", "cake vs. kick", "cake 和 kick 拼写易混", "办理酒店入住",
       "用户把 Her cake is amazing 误译成“他踢得很棒”",
       "cake = 蛋糕；kick = 踢",
       "文档内部已提示：是“蛋糕”不是“踢”，别混",
       "cake ≠ kick：cake 是蛋糕，kick 才是踢"),
    F("F004", "smell/taste 后接形容词", "感官动词用法", "点外卖口味过敏",
       "易误接副词",
       "smell/taste 是系动词，后接形容词（smells terrible, tastes great）",
       "系动词后接表语形容词，不接副词",
       "smell / taste 后面跟形容词（结论），不跟副词"),
    F("F005", "反义疑问句", "陈述句加简短反问", "反义疑问句",
       "用户需重点掌握“尾巴”句",
       "陈述否定则反问肯定（weren't we），陈述肯定则反问否定（isn't it）",
       "反义疑问句前后肯否相反",
       "We weren't in a good mood, were we? / Her cake is amazing, isn't it?"),
    F("F006", "fiancé / fiancée 性别区分", "未婚夫/未婚妻", "定语从句",
       "用户可能混淆 fiancé（未婚夫）与 fiancée（未婚妻）",
       "fiancé 指未婚夫，fiancée 指未婚妻",
       "两个词拼写相近，仅末尾 e 与 é 之分",
       "What's that singer's fiancé like? 原文译作“未婚妻”"),
    F("F007", "Yao Ming 拼写", "姚明的英文名", "定语从句",
       "原文把姚明写成 Yang Ming",
       "姚明英文名应为 Yao Ming",
       "常见人名，拼音正确写法为 Yao Ming",
       "Do you know Yang Ming, the former NBA player?"),
]

difficult["items"] = f
difficult["meta"]["total"] = len(f)
save("difficult.json", difficult)
print("完成语法、对话、难点。")
