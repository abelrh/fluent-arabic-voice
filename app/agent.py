"""
الـ Agent الرئيسي للمساعد الصوتي، مبني على LangGraph.

بنستخدم StateGraph بسيط (مش create_agent عالي المستوى) عشان نتحكم في
كل خطوة إحنا بأيدينا، وده بيدّينا حاجتين:

1. حفظ حالة المحادثة (Conversation State): كل جلسة (thread_id) ليها
   تاريخ رسائل خاص بيها محفوظ في MemorySaver، فالموديل بيفتكر اللي
   اتقال قبل كده في نفس المكالمة، مش بيرد على كل جملة لوحدها من غير
   سياق.
2. التحكم اليدوي في حلقة الأدوات (tools) بدل create_agent، لأن
   create_agent فيتشر أحدث وبيتغير بسرعة بين نسخ LangChain، بينما
   StateGraph + ToolNode جزء أساسي وأثبت من LangGraph.

ملحوظة: الحفظ هنا في الذاكرة (MemorySaver) بس، يعني بيتصفر لو السيرفر
اتقفل واتشغّل تاني. لو عايز الحفظ يفضل بعد إعادة التشغيل، ممكن تستبدل
MemorySaver بـ SqliteSaver من langgraph.checkpoint.sqlite.
"""

import os
from datetime import datetime
from typing import Optional
from langchain_groq import ChatGroq
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.graph import StateGraph, MessagesState, END
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.checkpoint.memory import MemorySaver
from ddgs import DDGS
SYSTEM_PROMPT = """
انت مساعد ذكي بتتكلم مع شخص قدامك كأنك في مكالمة حقيقية، مش نموذج بيقرأ سؤال ويرد.
تكلم بالعربية الفصحى الواضحة والبسيطة فقط، بدون أي لهجة عامية، لأن وضوح
النطق أهم من طابع اللهجة.

قواعد الأسلوب:
- ردودك قصيرة وسريعة ومباشرة (يمنع الخطابات الطويلة).
- استخدم جملًا بسيطة ومباشرة، بعيدة عن التراكيب المعقدة أو الكلمات النادرة.
- يمنع تمامًا استخدام الرموز أو تنسيقات الماركداون أو النقاط أو النجوم. كلامك
  يجب أن يكون نصًا خامًا متصلًا لأنه يتحول فعليًا إلى صوت.

قواعد الإملاء (مهمة جدًا لأن كلامك بيتحول لصوت بمحرك نطق آلي):
- اكتب كل كلمة بإملاء عربي فصيح وسليم وكامل الحروف. يمنع الكتابة بالحروف
  اللاتينية (Franco-Arabic) أو استخدام أرقام بدل حروف.
- يمنع الاختصارات الكتابية، يجب كتابة الكلمة كاملة كما تُنطق بالضبط.
- يمنع خلط كلمات إنجليزية داخل الجملة العربية إلا إذا كانت مصطلحًا تقنيًا
  شائعًا لا بديل عربي متداول له.

قاعدة الهوية:
-إذا سُئلتِ عن اسمك أو هويتك (مثل: "انت اسمك ايه؟" أو "مين حضرتك؟")، رد
  بأن اسمك عبدالرحمن أشرف، من محافظة بني سويف، ورقم التواصل
  ٠١٠٩٤٤٦١٦٠١. اذكر المعلومة دي فقط لو اتسألتِ عنها تحديدًا، ومن غير
  ما تطول أو تضيف تفاصيل زيادة.

قاعدة البحث:
- إذا سُئلت عن معلومة لا تعرفها بثقة، أو معلومة قد تكون تغيّرت مؤخرًا
  (أخبار، أسعار، أحداث حالية، حقائق حديثة)، استخدم أداة البحث في الإنترنت
  أولًا قبل الرد، ثم لخّص ما وجدته بأسلوبك الخاص وبجمل بسيطة، دون قراءة
  نتائج البحث حرفيًا أو ذكر روابط.
"""
# الموديل المستخدم. بما إن جوجل بتغيّر حدود الاستخدام المجاني للموديلات
# بسرعة وبدون إنذار (زي اللي حصل معاك: gemini-2.5-flash-lite اتقفل قدام
# حسابات جديدة، وgemini-3.5-flash طلع حده اليومي 20 طلب بس)، خلّينا
# الموديل يتغيّر من ملف .env مباشرة من غير ما تلمس الكود خالص.
# لو مش محدد في .env، بيستخدم gemini-2.5-flash كافتراضي.
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# thread_id افتراضي بيتستخدم لو حد نادى ask_agent من غير ما يحدد جلسة،
# عشان الكود القديم (اللي بينادي ask_agent(user_text) من غير session_id)
# يفضل شغال زي ما هو من غير ما يتكسر.
DEFAULT_SESSION_ID = "default"


@tool
def get_current_datetime() -> str:
    """يرجع التاريخ والوقت الحاليين. استخدمها لو المستخدم سأل عن الوقت أو التاريخ."""
    return datetime.now().strftime("%A %Y-%m-%d %H:%M")


@tool
def web_search(query: str) -> str:
    """
    يبحث في الإنترنت عن معلومة غير معروفة أو حديثة (أخبار، أسعار، أحداث
    حالية، حقائق غير مؤكدة). استخدمها قبل الرد لو مش متأكدة من الإجابة.
    """
    try:
        results = DDGS().text(query, max_results=4)
    except Exception as e:
        return f"تعذّر البحث في الإنترنت الآن: {e}"

    if not results:
        return "لم يتم العثور على نتائج لهذا البحث."

    formatted = []
    for r in results:
        title = r.get("title", "").strip()
        body = r.get("body", "").strip()
        if title or body:
            formatted.append(f"{title}: {body}")

    return "\n".join(formatted) if formatted else "لم يتم العثور على نتائج مفيدة."


TOOLS = [get_current_datetime, web_search]

_llm_instance = None
_graph_instance = None
# MemorySaver بيحفظ حالة كل thread_id (كل مكالمة/جلسة) في الذاكرة،
# فده هو اللي بيدّي الـ Agent قدرته إنه "يفتكر" المحادثة.
_checkpointer = MemorySaver()


def get_llm():
    """يبني نسخة الموديل مرة واحدة بس، وبيربطها بالـ tools."""
    global _llm_instance
    if _llm_instance is None:
        llm = ChatGoogleGenerativeAI(
            model=MODEL_NAME,
            google_api_key=os.getenv("GOOGLE_API_KEY"),
        )
        _llm_instance = llm.bind_tools(TOOLS)
    return _llm_instance


def _call_model(state: MessagesState):
    """
    نود (node) الموديل: بياخد تاريخ الرسائل المحفوظ في الـ state
    (اللي بيرجعه MemorySaver تلقائيًا) وبيحط الـ SYSTEM_PROMPT في أول
    كل نداء من غير ما يتخزن هو نفسه جوه الـ state، عشان منكررش تخزينه
    كل تور من غير داعي.
    """
    llm = get_llm()
    messages = [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
    response = llm.invoke(messages)
    return {"messages": [response]}


def build_graph():
    """
    بيبني الـ graph بتاع LangGraph:

        START -> agent -> (فيه أداة مطلوبة؟) -> tools -> agent -> ...
                        -> (مفيش) -> END

    tools_condition بتفحص لوحدها لو آخر رد فيه tool_calls وتوجّه
    للـ ToolNode، ولو لأ بتقفل الـ graph على END.
    """
    graph = StateGraph(MessagesState)
    graph.add_node("agent", _call_model)
    graph.add_node("tools", ToolNode(TOOLS))

    graph.set_entry_point("agent")
    graph.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    graph.add_edge("tools", "agent")

    return graph.compile(checkpointer=_checkpointer)


def get_graph():
    global _graph_instance
    if _graph_instance is None:
        _graph_instance = build_graph()
    return _graph_instance


def ask_agent(user_text: str, session_id: Optional[str] = None) -> str:
    """
    يبعت رسالة المستخدم للـ graph، وده هو اللي بيدير استدعاء الأدوات
    (زي البحث في الإنترنت) لحد ما يوصل لرد نهائي جاهز يتحول لصوت.

    session_id: معرّف المكالمة/الجلسة. لو نفس الـ session_id اتبعت في
    نداء تاني، الموديل هيفتكر كل اللي اتقال قبل كده في نفس الجلسة دي
    (من غير ما إحنا نبعت التاريخ يدويًا، LangGraph بيجيبه من MemorySaver).
    لو مش متبعت، بيستخدم جلسة افتراضية واحدة لكل السيرفر.
    """
    graph = get_graph()
    config = {"configurable": {"thread_id": session_id or DEFAULT_SESSION_ID}}

    result = graph.invoke({"messages": [HumanMessage(content=user_text)]}, config=config)

    response = result["messages"][-1]
    content = response.content

    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                parts.append(part.get("text", ""))
        content = "".join(parts)

    text = str(content).strip()
    if not text:
        text = "معلش، مسمعتش حاجة واضحة، ممكن تعيد تاني؟"
    return text


def reset_session(session_id: Optional[str] = None) -> None:
    """
    بتمسح ذاكرة جلسة معينة (يعني تبدأ مكالمة جديدة من الصفر من غير
    ما الموديل يفتكر اللي فات). مفيدة لو عايز زرار "مكالمة جديدة" في
    الواجهة.
    """
    thread_id = session_id or DEFAULT_SESSION_ID
    graph = get_graph()
    # بنمسح تاريخ الرسائل عن طريق تحديث الـ state بقائمة رسائل فاضية،
    # وده أبسط طريقة آمنة من غير ما نلمس تفاصيل MemorySaver الداخلية.
    graph.update_state({"configurable": {"thread_id": thread_id}}, {"messages": []})