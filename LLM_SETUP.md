# 🔄 איך להחליף בין OpenAI ל-Groq (חינמי!)

המערכת תומכת בשני ספקי AI:
- **OpenAI** (GPT-4o) - בתשלום, איכות מעולה
- **Groq** (Llama 3.1-70b) - **חינמי לחלוטין!** מהיר מאוד

---

## 🚀 מעבר מהיר ל-Groq (3 צעדים)

### 1️⃣ קבל API Key חינמי מ-Groq

1. לך ל-https://console.groq.com
2. **Sign up** עם Google/GitHub (חינם!)
3. לחץ על **API Keys** בתפריט
4. לחץ **Create API Key**
5. העתק את המפתח (מתחיל ב-`gsk_...`)

### 2️⃣ עדכן את `.env`

פתח את הקובץ `.env` ושנה:

```bash
# שנה מ-openai ל-groq
LLM_PROVIDER=groq

# הוסף את ה-API Key של Groq (בשורה חדשה או הסר # מהשורה הקיימת)
GROQ_API_KEY=gsk_your_key_here
```

### 3️⃣ התקן את החבילה

```bash
pip install langchain-groq
```

**זהו! המערכת עכשיו משתמשת ב-Groq חינם! 🎉**

---

## 🔁 חזרה ל-OpenAI

אם תרצה לחזור ל-OpenAI, פשוט שנה ב-`.env`:

```bash
LLM_PROVIDER=openai
```

---

## 📊 השוואה מהירה

| תכונה | OpenAI (GPT-4o) | Groq (Llama 3.1-70b) |
|-------|-----------------|----------------------|
| **מחיר** | $2.50/challenge | **חינמי לחלוטין!** |
| **מהירות** | בינונית | מהר מאוד |
| **איכות קוד** | מעולה | טובה מאוד |
| **Rate Limit** | גבוה | 30 req/min (מספיק) |
| **Setup** | צריך כרטיס אשראי | חינם, רק Sign Up |

---

## 🎯 מודלים זמינים

### OpenAI:
```bash
LLM_MODEL=gpt-4o           # המלצה (ברירת מחדל)
LLM_MODEL=gpt-4-turbo      # אלטרנטיבה
LLM_MODEL=gpt-3.5-turbo    # זול יותר אבל פחות טוב
```

### Groq:
```bash
LLM_MODEL=llama-3.3-70b-versatile    # המלצה (ברירת מחדל) - הכי טוב לקוד
LLM_MODEL=llama-3.1-8b-instant       # מהיר יותר, פחות טוב
LLM_MODEL=mixtral-8x7b-32768         # טוב גם כן
LLM_MODEL=gemma2-9b-it               # אלטרנטיבה

# הערה: llama-3.1-70b-versatile הופסק בדצמבר 2024
```

---

## 🌐 שימוש ב-HuggingFace Spaces

ב-HuggingFace Spaces, הוסף את המשתנים ב-**Settings → Repository secrets**:

### לשימוש ב-Groq (חינם):
```
LLM_PROVIDER=groq
GROQ_API_KEY=gsk_your_key_here
```

### לשימוש ב-OpenAI:
```
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-proj-your_key_here
```

---

## ❓ שאלות נפוצות

**Q: האם Groq באמת חינמי?**
A: כן! לחלוטין. יש rate limits (30 requests/min) אבל זה מספיק למערכת שלנו.

**Q: איזה ספק עדיף?**
A: אם אין לך תקציב - **Groq** מעולה ובחינם. אם יש תקציב - **OpenAI** קצת יותר טוב.

**Q: אפשר להחליף באמצע?**
A: כן! פשוט שנה את `LLM_PROVIDER` ב-`.env` והפעל מחדש את האפליקציה.

**Q: המערכת תפסיק לעבוד אם אחליף?**
A: לא! הקוד זהה לגמרי, רק הספק משתנה.

---

## 🐛 פתרון בעיות

### שגיאה: "No module named 'langchain_groq'"
```bash
pip install langchain-groq
```

### שגיאה: "Invalid API key"
בדוק שהמפתח נכון ושה-`LLM_PROVIDER` תואם לספק:
- Groq: מפתח מתחיל ב-`gsk_`
- OpenAI: מפתח מתחיל ב-`sk-`

### שגיאה: "Rate limit exceeded" (Groq)
חכה דקה אחת - Groq מגביל ל-30 requests לדקה (זה מספיק כל עוד לא מריצים 100 סטודנטים במקביל).

---

## 💡 טיפ: בדיקה מהירה

אחרי שינוי הספק, הרץ:
```bash
python -c "from llm_config import get_provider_name; print(get_provider_name())"
```

אמור להדפיס:
- `OpenAI` או
- `Groq (Free)`

---

**זהו! עכשיו אפשר להחליף בקלות בין OpenAI ל-Groq! 🚀**
