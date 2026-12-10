from flask import Flask, jsonify, render_template, request
import os
import random

app = Flask(__name__)

# 倉頡字根映射表（中文字根）
CANGJIE_ROOTS = {
    "a": "日", "b": "月", "c": "金", "d": "木", "e": "水",
    "f": "火", "g": "土", "h": "竹", "i": "戈", "j": "十",
    "k": "大", "l": "中", "m": "一", "n": "弓", "o": "人",
    "p": "心", "q": "手", "r": "口", "s": "尸", "t": "廿",
    "u": "山", "v": "女", "w": "田", "x": "難", "y": "卜",
    "z": "重",
}

CHINESE_NAMES = ["小明", "小紅", "小華", "小剛", "小麗"]
CHINESE_PLACES = ["公園", "學校", "圖書館", "超市", "咖啡店"]
CHINESE_ACTIONS = ["散步", "學習", "看書", "購物", "喝咖啡"]
CHINESE_WEATHER = ["晴朗", "陰天", "下雨", "多雲", "刮風"]
CHINESE_OBJECTS = ["書", "水果", "咖啡", "筆記本", "手機"]
CHINESE_SENTENCE_TEMPLATES = [
    "{name}今天去了{place}，天氣很{weather}。",
    "{name}在{place}{action}，感覺很愉快。",
    "{name}買了一些{object}，準備帶回家。",
    "在{place}，{name}遇到了朋友，一起{action}。",
    "{name}覺得{weather}的日子最適合{action}。",
]

ENGLISH_NAMES = ["Tom", "Mary", "John", "Alice", "Bob"]
ENGLISH_PLACES = ["park", "school", "library", "supermarket", "cafe"]
ENGLISH_ACTIONS = ["walking", "studying", "reading", "shopping", "drinking coffee"]
ENGLISH_WEATHER = ["sunny", "cloudy", "rainy", "windy", "foggy"]
ENGLISH_OBJECTS = ["book", "fruit", "coffee", "notebook", "phone"]
ENGLISH_SENTENCE_TEMPLATES = [
    "{name} went to the {place} today, and the weather was {weather}.",
    "{name} is {action} at the {place} and feels very happy.",
    "{name} bought some {object} to take home.",
    "At the {place}, {name} met a friend and they started {action} together.",
    "{name} thinks a {weather} day is perfect for {action}.",
]


def load_cangjie_dict() -> dict[str, str]:
    """從打包於 src 目錄下的 dime_cangjie.txt 載入倉頡碼表。"""
    mapping: dict[str, str] = {}
    dict_path = os.path.join(os.path.dirname(__file__), "dime_cangjie.txt")
    try:
        with open(dict_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    parts = line.split()
                    if len(parts) >= 2:
                        mapping[parts[1]] = parts[0]
    except FileNotFoundError:
        print(f"找不到倉頡碼表: {dict_path}")
    return mapping


cangjie_dict = load_cangjie_dict()


def convert_to_cangjie_roots(code: str) -> str:
    """將英文倉頡字碼轉換為中文字根顯示。"""
    return "".join(CANGJIE_ROOTS.get(c.lower(), c) for c in code)


def split_question_lines(content: str) -> tuple[list[str], int]:
    """將題庫文字依換行與每段最多 20 字切片，回傳題目清單與總字數。"""
    lines = [line.strip() for line in content.split("\n") if line.strip()]
    questions: list[str] = []
    for line in lines:
        if len(line) > 20:
            for i in range(0, len(line), 20):
                questions.append(line[i : i + 20])
        else:
            questions.append(line)
    total_chars = sum(len(q) for q in questions)
    return questions, total_chars


@app.route("/")
def index():
    """渲染打字練習主頁面。"""
    return render_template("index.html")


@app.route("/generate_questions", methods=["POST"])
def generate_questions():
    """依指定字數與語言隨機生成練習句子。"""
    data = request.get_json(silent=True) or {}
    try:
        word_count = int(data.get("word_count", 50))
        if word_count <= 0 or word_count > 10000:
            return jsonify({"error": "字數必須介於 1 至 10000 之間"}), 400
    except (ValueError, TypeError):
        return jsonify({"error": "字數必須為有效數字"}), 400

    language = data.get("language", "chinese")
    if language == "english":
        names, places, actions, weather, objects, templates = (
            ENGLISH_NAMES,
            ENGLISH_PLACES,
            ENGLISH_ACTIONS,
            ENGLISH_WEATHER,
            ENGLISH_OBJECTS,
            ENGLISH_SENTENCE_TEMPLATES,
        )
    else:
        names, places, actions, weather, objects, templates = (
            CHINESE_NAMES,
            CHINESE_PLACES,
            CHINESE_ACTIONS,
            CHINESE_WEATHER,
            CHINESE_OBJECTS,
            CHINESE_SENTENCE_TEMPLATES,
        )

    questions: list[str] = []
    total_chars = 0
    while total_chars < word_count:
        sentence = random.choice(templates).format(
            name=random.choice(names),
            place=random.choice(places),
            action=random.choice(actions),
            weather=random.choice(weather),
            object=random.choice(objects),
        )
        if len(sentence) > 30:
            sentence = sentence[:30]
        if total_chars + len(sentence) > word_count:
            sentence = sentence[: word_count - total_chars]
        questions.append(sentence)
        total_chars += len(sentence)

    return jsonify({"questions": questions, "total_chars": total_chars})


@app.route("/get_cangjie", methods=["POST"])
def get_cangjie():
    """備援查碼端點：查詢單一中文字的倉頡字根。"""
    data = request.get_json(silent=True) or {}
    char = data.get("char", "")
    english_code = cangjie_dict.get(char, "未知的倉頡碼")
    cangjie_code = (
        convert_to_cangjie_roots(english_code)
        if english_code != "未知的倉頡碼"
        else english_code
    )
    return jsonify({"char": char, "cangjie": cangjie_code})
