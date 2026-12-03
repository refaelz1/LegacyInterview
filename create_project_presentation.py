from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.enum.shapes import MSO_SHAPE
from pathlib import Path

OUT = Path(__file__).resolve().parent / "Legacy_Code_Challenge_Project_Final.pptx"
prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)

NAVY = RGBColor(20,39,31); GREEN = RGBColor(23,99,78); CORAL = RGBColor(212,84,61)
CREAM = RGBColor(240,243,237); WHITE = RGBColor(252,253,249); INK = RGBColor(24,37,31)
MUTED = RGBColor(100,115,106); LINE = RGBColor(213,222,215); BLUE = RGBColor(60,119,138)

slides=[]
def bg(slide, color=CREAM):
    slide.background.fill.solid(); slide.background.fill.fore_color.rgb=color

def tb(slide,text,x,y,w,h,size=18,color=INK,bold=False,align=PP_ALIGN.RIGHT):
    sh=slide.shapes.add_textbox(Inches(x),Inches(y),Inches(w),Inches(h)); tf=sh.text_frame
    tf.clear(); tf.word_wrap=True
    p=tf.paragraphs[0]; p.text=text; p.alignment=align
    p.font.name='Aptos'; p.font.size=Pt(size); p.font.bold=bold; p.font.color.rgb=color
    try:
        p._element.get_or_add_rPr().set('rtl','1')
    except Exception:
        pass
    return sh

def title(slide, eyebrow, heading, dark=False):
    c=RGBColor(216,239,156) if dark else GREEN
    tb(slide,eyebrow,.65,.38,12,.30,10,c,True)
    tb(slide,heading,.65,.82,12,.55,28,WHITE if dark else INK,True)
    line=slide.shapes.add_shape(MSO_SHAPE.RECTANGLE,Inches(.65),Inches(1.50),Inches(12),Inches(.02)); line.fill.solid(); line.fill.fore_color.rgb=LINE if not dark else RGBColor(70,90,80); line.line.fill.background()

def foot(slide,n,dark=False):
    tb(slide,f"Legacy Code Challenge  |  {n:02d}",.65,7.12,12,.20,8,RGBColor(169,185,172) if dark else MUTED,False,PP_ALIGN.LEFT)

def card(slide,x,y,w,h,heading,body,accent=GREEN,dark=False):
    sh=slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,Inches(x),Inches(y),Inches(w),Inches(h)); sh.fill.solid(); sh.fill.fore_color.rgb=RGBColor(33,56,43) if dark else WHITE; sh.line.color.rgb=RGBColor(90,110,100) if dark else LINE
    bar=slide.shapes.add_shape(MSO_SHAPE.RECTANGLE,Inches(x),Inches(y),Inches(.09),Inches(h)); bar.fill.solid(); bar.fill.fore_color.rgb=accent; bar.line.fill.background()
    tb(slide,heading,x+.25,y+.18,w-.45,.35,15,WHITE if dark else INK,True)
    tb(slide,body,x+.25,y+.62,w-.45,h-.78,11,RGBColor(183,196,206) if dark else MUTED)

# 1
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s,NAVY)
tb(s,"פרויקט גמר  |  2026",8.7,.55,3.8,.35,11,RGBColor(216,239,156),True)
tb(s,"Legacy Code Challenge",.72,1.45,11.9,.85,36,WHITE,True)
tb(s,"פלטפורמה לימודית לתרגול Debugging באמצעות\nבאגים אמיתיים ומערכת AI",.72,2.55,8.1,1.15,22,RGBColor(183,196,206))
box=s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,Inches(9.55),Inches(2.15),Inches(2.55),Inches(2.55)); box.fill.solid(); box.fill.fore_color.rgb=RGBColor(33,56,43); box.line.color.rgb=RGBColor(102,133,110)
tb(s,"</>",9.55,2.62,2.55,.65,34,RGBColor(216,239,156),True,PP_ALIGN.CENTER)
tb(s,"DEBUG\nTEST\nFIX\nSUBMIT",9.55,3.35,2.55,1.05,12,WHITE,True,PP_ALIGN.CENTER)
foot(s,1,True)

# 2
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"תוכן המצגת","מה נדבר על הפרויקט?")
items=[("01","מטרות וצרכי משתמש"),("02","הבעיה והפתרון"),("03","חוויית השימוש"),("04","ארכיטקטורה וטכנולוגיות"),("05","יצירת האתגר והטסטים"),("06","אבטחה והרשאות"),("07","סקורינג ותשתיות"),("08","הדגמה ותוצאות")]
for i,(n,t) in enumerate(items):
    col=i%2; row=i//2; x=6.65 if col==0 else .65; y=1.95+row*1.18
    tb(s,n,x,y,.65,.32,11,GREEN,True); tb(s,t,x+.65,y-.02,5.1,.48,17,INK,True)
foot(s,2)

# 3
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"הבעיה והצורך","Debugging הוא מיומנות קשה ללימוד")
card(s,.65,1.95,3.85,3.65,"קשה להתאמן","נדרש מאגר דוגמאות מגוונות, קלטים אמיתיים ומשוב מדויק.",CORAL)
card(s,4.74,1.95,3.85,3.65,"קשה לאבחן","תיקון טעות בודדת קשה לבדיקה ידנית; צריך public ו־secret tests.",BLUE)
card(s,8.83,1.95,3.85,3.65,"קשה לשמור הקשר","הסטודנט צריך שמירת קוד, היסטוריה והמשך מאיפה שנפסק.",GREEN)
tb(s,"פתרון: מערכת שמייצרת אתגר, מזריקה באגים, בונה טסטים ומנהלת את כל תהליך הלמידה.",.65,6.12,12,.55,15,INK,True,PP_ALIGN.CENTER)
foot(s,3)

# 4
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"קהל יעד","למי המערכת מיועדת?")
card(s,.65,1.9,3.85,4.2,"סטודנטים","מצטרפים בקוד או קישור ישיר, מתמודדים עם באג אמיתי, מריצים טסטים ומגישים.",GREEN)
card(s,4.74,1.9,3.85,4.2,"מרצים","מכינים repositories, פותחים rounds ומגדירים timer, צ׳אט והרשאות.",CORAL)
card(s,8.83,1.9,3.85,4.2,"אדמינים","מאשרים הרשאות מרצה, מנהלים נתונים ומפקחים על פעילות.",BLUE)
foot(s,4)

# 5
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"חוויית משתמש","מה המשתמש עושה?")
steps=[("התחברות","HF / Google"),("הצטרפות","Code / קישור"),("Debugging","עריכת קוד"),("בדיקה","Terminal tests"),("הגשה","ציון ורפלקציה"),("המשך","Save / Resume")]
for i,(h,b) in enumerate(steps):
    x=.65+i*2.02
    c=s.shapes.add_shape(MSO_SHAPE.OVAL,Inches(x),Inches(2.45),Inches(.9),Inches(.9)); c.fill.solid(); c.fill.fore_color.rgb=GREEN if i%2==0 else CORAL; c.line.fill.background()
    tb(s,str(i+1),x,2.63,.9,.25,13,WHITE,True,PP_ALIGN.CENTER)
    tb(s,h,x-.28,3.5,1.45,.35,13,INK,True,PP_ALIGN.CENTER)
    tb(s,b,x-.55,4.0,2.0,.75,10,MUTED,False,PP_ALIGN.CENTER)
foot(s,5)

# 6
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"ארכיטקטורה","React + FastAPI + Supabase")
card(s,.65,2.0,2.55,3.8,"Frontend","React · TypeScript · Vite · Monaco Editor",GREEN)
card(s,3.55,2.0,2.55,3.8,"API","FastAPI · Session · Challenge jobs · Submission jobs",BLUE)
card(s,6.45,2.0,2.55,3.8,"Generation","LangGraph · LLM · Bug injection · Test generation",CORAL)
card(s,9.35,2.0,2.55,3.8,"Persistence","Supabase · Progress · Rounds · Submissions",RGBColor(154,100,22))
tb(s,"Docker / Hugging Face Spaces",4.15,6.25,5,.4,13,MUTED,True,PP_ALIGN.CENTER)
foot(s,6)

# 7
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"צינור יצירת אתגר","8 שלבים לפני שהתלמיד מקבל את הקוד")
steps=[("1","Clone repository"),("2","Map Python files"),("3","Select target"),("4","Generate tests"),("5","Inject bug"),("6","Verify original vs buggy"),("7","Build wrappers/refactoring"),("8","Deploy private bundle")]
for i,(n,t) in enumerate(steps):
    col=i%4; row=i//4
    card(s,.65+col*3.05,2.05+row*1.75,2.65,1.25,f"שלב {n}",t,GREEN if i<4 else CORAL)
foot(s,7)

# 8
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"יצירת טסטים ובאגים","אמינות לפני העלות")
card(s,.65,1.9,5.75,3.65,"10 טסטים לכל באג","5 ציבוריים · 5 סודיים\nלפחות 6 מזהים את הבאג\nלפחות 3 מזהים בכל צד",GREEN)
card(s,6.65,1.9,5.75,3.65,"Guard tests","טסטי שמירה\nעוברים גם בקוד המקולקל\nמונעים תיקון שמשבר התנהגות תקינה",BLUE)
tb(s,"הניקוד מבוסס על שינוי ביחס למצב הבאגי — ולא רק על PASS סופי.",.65,6.10,12,.55,15,INK,True,PP_ALIGN.CENTER)
foot(s,8)

# 9
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s,NAVY); title(s,"אבטחה והרשאות","מי רואה ומה עושה",True)
items=[("זיהוי","OAuth HF / Google"),("הרשאות","Instructor grant"),("Round access","Bearer code + one join"),("פתרון","רק ליוצר round"),("קוד","איטרציות ותיקונים פרטיים"),("סטורג׳","Private artifacts + Supabase")]
for i,(h,b) in enumerate(items):
    col=i%3; row=i//3
    card(s,.65+col*4.05,1.95+row*2.05,3.65,1.55,h,b,GREEN if i%2==0 else CORAL,True)
foot(s,9,True)

# 10
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"ניקוד והגשה","דטרמיניסטי + הערכת AI")
card(s,.65,1.95,3.85,3.7,"Test score · 90%","יחס PASS/FAIL על הטסטים הציבוריים והסודיים.",GREEN)
card(s,4.74,1.95,3.85,3.7,"LLM score · 10%","איכות, מלאות, minimality והבנת הבאג.",BLUE)
card(s,8.83,1.95,3.85,3.7,"Penalties","Hint penalty ו־scope penalty על שינויים שאינם קשורים לבאג.",CORAL)
tb(s,"הציון הסופי: מקסימום 100, עם הגנה מפני הגשה ללא שינוי בפונקציית הבאג.",.65,6.15,12,.55,15,INK,True,PP_ALIGN.CENTER)
foot(s,10)

# 11
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"תכונות מתקדמות","מה המערכת עושה מעבר לקוד")
features=["המשך מאיפה שנפסק","היסטוריית הרצות טסטים","Continue / Resume","קישורים ישירים ל־round","Managed rounds dashboard","צ׳אט והודעות AI","פרטי attempt למרצה","Submission ו־reflection","מצבי loading / timeout / error","UI רספונסיבי"]
for i,t in enumerate(features):
    col=i%2; row=i//2; x=.65+col*6.0; y=1.85+row*.78
    tb(s,"✓",x,y,.35,.32,14,GREEN,True); tb(s,t,x+.45,y-.02,5.25,.38,14,INK,True)
foot(s,11)

# 12
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"בדיקות ואיכות","מה כבר נבדק?")
card(s,.65,1.9,3.85,3.65,"Frontend","Vitest · RTL · UI panels · Resume · OAuth · Direct links",GREEN)
card(s,4.74,1.9,3.85,3.65,"Backend","pytest · API · Quota · Rounds · Resume · Scoring",BLUE)
card(s,8.83,1.9,3.85,3.65,"Integration","Supabase · Persistence · History · Security · Builds",CORAL)
tb(s,"Build ו־tests רצים לפני push ל־Hugging Face Spaces.",.65,6.15,12,.55,15,INK,True,PP_ALIGN.CENTER)
foot(s,12)

# 13 screenshots
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"הדגמה","שלושה מסכים להוספת צילום")
for i,(h,sub) in enumerate([("מסך התחברות","OAuth / Sign in"),("מסך אתגר","Editor / Timer / Tests"),("רשימות","Public / History / Managed rounds")]):
    x=.65+i*4.05
    sh=s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,Inches(x),Inches(1.95),Inches(3.65),Inches(3.85)); sh.fill.solid(); sh.fill.fore_color.rgb=WHITE; sh.line.color.rgb=LINE
    tb(s,h,x+.25,2.18,3.15,.45,16,INK,True,PP_ALIGN.CENTER)
    tb(s,"[ הוסף צילום מסך ]",x+.25,3.25,3.15,.45,11,MUTED,False,PP_ALIGN.CENTER)
    tb(s,sub,x+.25,4.70,3.15,.55,10,MUTED,False,PP_ALIGN.CENTER)
foot(s,13)

# 14
s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s); title(s,"המשך פיתוח","מה אפשר לשפר?")
card(s,.65,1.95,3.85,3.55,"מדידה","חשיפה אמיתית של tokens, costs ושיעורי כשל לפי stage.",BLUE)
card(s,4.74,1.95,3.85,3.55,"קנה־מדה","Marketplace של repos, difficulty tiers ו־challenge templates.",GREEN)
card(s,8.83,1.95,3.85,3.55,"Deploy","CI/CD מלא, telemetry, monitoring ו־audit logs.",CORAL)
tb(s,"שאלות?",.65,6.05,12,.70,34,INK,True,PP_ALIGN.CENTER)
foot(s,14)

prs.save(str(OUT)); print(OUT)
