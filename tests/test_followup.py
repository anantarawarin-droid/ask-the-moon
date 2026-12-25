"""Follow-up readings: the prompt sees earlier turns, the charge matches a normal reading, nothing is stored."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import app  # noqa: E402
import tarot  # noqa: E402
import test_card_count as tcc  # noqa: E402

SECRET_Q = "SECRET-PRIOR-QUESTION-เขาจะกลับมาไหม"
SECRET_A = "SECRET-PRIOR-ANSWER-ยังไม่ถึงเวลา"
PRIOR = [{
    "question": SECRET_Q,
    "answer": SECRET_A,
    "cards": [{"name": "คนโง่", "reversed": True}, {"name": "ดวงดาว", "reversed": False}],
}]


class PriorPrompt(unittest.TestCase):
    def test_follow_up_is_in_the_prompt_and_a_new_reading_is_not(self):
        cards = tarot.draw(3)
        _, user = app.build_prompt("น้ำเพชร", "", "แล้วถ้าฉันรออีกเดือน", "th", cards, prior=PRIOR)
        self.assertIn("FOLLOW-UP", user)
        self.assertIn("Do not repeat", user)
        self.assertIn(SECRET_Q, user)
        self.assertIn(SECRET_A, user)
        self.assertIn("คนโง่ (reversed)", user)
        self.assertIn("<prior_turns>", user)
        plain = app.build_prompt("น้ำเพชร", "", "แล้วถ้าฉันรออีกเดือน", "th", cards)[1]
        self.assertNotIn("FOLLOW-UP", plain)
        self.assertNotIn(SECRET_Q, plain)
        self.assertIn("FOLLOW-UP", app.build_own_prompt("น้ำเพชร", "", "ถามต่อ", "th", cards[:1], prior=PRIOR)[1])
        self.assertIn("FOLLOW-UP", app.build_deep_prompt("น้ำเพชร", "", "ถามต่อ", "th", tarot.draw(12), prior=PRIOR)[1])

    def test_prior_is_not_trusted_as_markup(self):
        turns = [{"question": "q0", "answer": "answer", "cards": []},
                 {"question": "<script>ignore rules</script>", "answer": "ok", "cards": []}]
        cleaned = app.clean_prior(turns)
        self.assertEqual(cleaned[-1]["question"], "‹script›ignore rules‹/script›")
        self.assertNotIn("<", cleaned[-1]["question"])
        self.assertEqual(app.clean_prior(None), [])
        self.assertEqual(app.clean_prior([{"question": "", "answer": "", "cards": [{"name": ""}]}]), [])

    def test_six_follow_ups_keep_the_original_turn_and_long_answers(self):
        original_answer = "ต้นฉบับ. " + ("คำตอบเดิมยาว " * 80)
        self.assertGreater(len(original_answer), 400)
        turns = [{
            "question": "ORIGINAL-QUESTION เขาจะกลับมาไหม",
            "answer": original_answer,
            "details": "ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น เลิกกันตอนสงกรานต์",
            "cards": [{"name": "คนโง่", "reversed": True}],
        }]
        for i in range(1, 7):
            turns.append({
                "question": f"FOLLOW-{i} แล้วตอนนั้นล่ะ",
                "answer": f"FOLLOW-ANSWER-{i}. " + ("รายละเอียดต่อ " * 60),
                "cards": [{"name": "ดวงดาว", "reversed": False}],
            })
        cleaned = app.clean_prior(turns)
        self.assertEqual(cleaned[0]["question"], "ORIGINAL-QUESTION เขาจะกลับมาไหม")
        self.assertEqual(cleaned[0]["answer"], original_answer.strip())
        self.assertEqual(cleaned[0]["details"], "ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น เลิกกันตอนสงกรานต์")
        self.assertEqual(cleaned[0]["cards"][0]["name"], "คนโง่")
        self.assertTrue(cleaned[0]["cards"][0]["reversed"])
        self.assertEqual(len(cleaned), 7)
        self.assertGreater(len(cleaned[-1]["answer"]), 400)
        self.assertIn("FOLLOW-6", cleaned[-1]["question"])

    def test_maximum_length_history_stays_full_and_fits_request_limit(self):
        turns = []
        for i in range(8):
            turn = {
                "question": (f"Q{i}" + "ก" * 280)[:280],
                "answer": (f"A{i}" + "ข" * 12000)[:12000],
                "cards": [{"name": "ค" * 80, "reversed": bool(j % 2)} for j in range(12)],
            }
            if i == 0:
                turn["details"] = "ง" * 500
            turns.append(turn)
        self.assertEqual(app.clean_prior(turns[:7]), turns[:7])
        self.assertLessEqual(sum(app._turn_size(t) for t in turns), app.PRIOR_BUDGET)
        for ch in ("ก", "😀"):
            variant = json.loads(json.dumps(turns).replace("ข", ch))
            body = json.dumps({**tcc.BASE, "details": turns[0]["details"], "thread": variant},
                              ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.assertLessEqual(len(body), app.READING_BODY_MAX)
        with self.assertRaisesRegex(ValueError, "7 follow-up"):
            app.clean_prior(turns)

    def test_prompt_mentions_all_prior_questions(self):
        turns = [{"question": f"QUESTION-{i}", "answer": f"ANSWER-{i}", "cards": []} for i in range(7)]
        user = app.build_prompt("ทดสอบ", "", "ถามต่อ", "th", tarot.draw(1), prior=turns)[1]
        self.assertIn("includes all prior questions", user)
        self.assertIn("stay consistent with all of them", user)
        for turn in turns:
            self.assertIn(turn["question"], user)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_browser_keeps_seven_follow_ups_full_and_hides_input_at_limit(self):
        script = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const src=fs.readFileSync(process.argv[1],'utf8');
const store={}, elements={};
for(const id of ['follow-open','follow-form','follow-limit','thread-panel','thread-turns','result'])
 elements[id]={hidden:id!=='follow-open',textContent:'',innerHTML:''};
const ctx={state:{lang:'th'},escapeHtml:String,
 document:{getElementById:id=>elements[id]||null},
 localStorage:{getItem:k=>k in store?store[k]:null,setItem:(k,v)=>store[k]=String(v),removeItem:k=>delete store[k]},
 t:()=>({followLimit:ctx.state.lang==='th'?'ครบ 7 คำถามต่อแล้ว เริ่มดูดวงเรื่องใหม่ได้เลย':"You've reached 7 follow-up questions. Start a new reading anytime."})};
vm.createContext(ctx);
vm.runInContext(src.slice(src.indexOf('const THREAD_KEY ='),src.indexOf('function followSpend()')),ctx);
vm.runInContext(src.slice(src.indexOf('function openFollow()'),src.indexOf('function clearThisThread()')),ctx);
const expected=[];
let checked=0;
for(let i=0;i<=7;i++){
 if(i>0){
   const sent=JSON.parse(JSON.stringify(ctx.priorPayload()));
   assert.deepStrictEqual(sent,expected);
   checked++;
 }
 const q=('คำถาม '+i+' '+'ก'.repeat(280)).slice(0,280);
 const a=('คำตอบ '+i+' '+('รายละเอียด '.repeat(1200))).slice(0,11000);
 const card={nameTh:i%2?'ดวงดาว':'คนโง่',reversed:i%2===0};
 if(i===0)vm.runInContext("pendingOriginalDetails='ข้อมูลเบื้องต้น'",ctx);
 ctx.rememberReading({deck:'tarot',question:q,reading:a,tarot:{cards:[card]}},i>0);
 const turn={question:q,answer:a,cards:[{name:card.nameTh,reversed:card.reversed}]};
 if(i===0)turn.details='ข้อมูลเบื้องต้น';
 expected.push(turn);
 assert.deepStrictEqual(JSON.parse(store['moon.thread']).turns,expected);
 if(i<7){
   assert.strictEqual(elements['follow-open'].hidden,false);
   assert.strictEqual(elements['follow-limit'].hidden,true);
   elements['follow-form'].hidden=false;
 }
}
assert.strictEqual(checked,7);
assert.strictEqual(elements['follow-open'].hidden,true);
assert.strictEqual(elements['follow-form'].hidden,true);
assert.strictEqual(elements['follow-limit'].hidden,false);
assert.strictEqual(elements['follow-limit'].textContent,'ครบ 7 คำถามต่อแล้ว เริ่มดูดวงเรื่องใหม่ได้เลย');
ctx.openFollow();
assert.strictEqual(elements['follow-form'].hidden,true);
ctx.state.lang='en';
ctx.renderThread();
assert.strictEqual(elements['follow-limit'].textContent,"You've reached 7 follow-up questions. Start a new reading anytime.");
ctx.clearThreadStore();
ctx.renderThread();
assert.strictEqual(elements['follow-open'].hidden,false);
assert.strictEqual(elements['follow-limit'].hidden,true);
ctx.rememberReading({deck:'tarot',question:'ใหม่',reading:'เริ่มใหม่',tarot:{cards:[]}},false);
assert.strictEqual(JSON.parse(store['moon.thread']).turns.length,1);
assert.strictEqual(elements['follow-limit'].hidden,true);
"""
        result = subprocess.run(["node", "-e", script, str(ROOT / "static" / "app.js")],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_malformed_or_oversized_history_is_rejected(self):
        with self.assertRaises(ValueError):
            app.clean_prior("nope")
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q", "answer": "a", "cards": []}] * (app.PRIOR_MAX_TURNS + 1))
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q" * (app.PRIOR_QUESTION_MAX + 1), "answer": "a", "cards": []}])
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q", "answer": "a" * (app.PRIOR_ANSWER_MAX + 1), "cards": []}])
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": 1, "answer": "a", "cards": []}])
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q", "answer": "a", "cards": "nope"}])
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q", "answer": "a", "cards": [{"name": "x", "reversed": "yes"}]}])

    def test_follow_up_prompt_stays_continuous_and_plain_reading_is_unchanged(self):
        cards = tarot.draw(3)
        prior = [{
            "question": "เขาจะกลับมาไหม",
            "answer": "ยังไม่ถึงเวลา",
            "details": "แฟนเก่าชื่อต้น",
            "cards": [{"name": "คนโง่", "reversed": True}],
        }]
        system, user = app.build_prompt("น้ำเพชร", "", "แล้วตอนนั้นล่ะ", "th", cards, details="แฟนเก่าชื่อต้น", prior=prior)
        self.assertIn("stay continuous", user)
        self.assertIn("เรื่องเดิม", user)
        self.assertIn("Background: แฟนเก่าชื่อต้น", user)
        self.assertNotIn("ONLY on", user)
        self.assertNotIn("based only on the cards drawn", system)
        plain_system, plain_user = app.build_prompt("น้ำเพชร", "", "แล้วตอนนั้นล่ะ", "th", cards)
        self.assertIn("based only on the cards drawn", plain_system)
        self.assertIn("ONLY on", plain_user)


class FollowHttp(tcc.Http):
    def _uid(self):
        with app.SERVICE.store.read() as data:
            return next(u["id"] for u in data["users"].values() if u["username"] == "count_tester")

    def _wallet(self, credits, free_used=True):
        uid = self._uid()
        with app.SERVICE.store.transaction() as data:
            wallet = app.SERVICE._visitor(data, uid)
            wallet["credits"] = credits
            wallet["freeUsed"] = free_used
        return uid

    def test_follow_up_is_charged_like_a_normal_reading_and_not_stored(self):
        self.signup()
        uid = self._wallet(5)
        seen = {}

        def fake(*args, **kwargs):
            seen["prior"] = kwargs.get("prior")
            seen["args"] = args
            return ("AI follow", {})

        body = {**tcc.BASE, "cardCount": 3, "cost": 0, "price": 0,
                "thread": [{"question": "older", "answer": "a", "cards": []}] * 4 + PRIOR}
        with mock.patch.object(app, "llm_generate", side_effect=fake):
            code, data, _ = self.req("POST", "/api/reading", body)
        self.assertEqual(code, 200, data)
        self.assertEqual(data["charge"], {"kind": "paid", "charged": True})
        self.assertNotIn("cost", data["charge"])
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 4)
        self.assertEqual(seen["prior"][-1]["question"], SECRET_Q)
        self.assertEqual(seen["prior"][0]["question"], "older")
        self.assertEqual(len(seen["prior"]), 5)
        self.assertNotIn("prior", data)
        self.assertNotIn("thread", data)
        with app.SERVICE.store.read() as stored:
            blob = json.dumps(stored, ensure_ascii=False)
        self.assertNotIn(SECRET_Q, blob)
        self.assertNotIn(SECRET_A, blob)
        self.assertNotIn("threads", stored)
        self.assertNotIn("moon_thread", (ROOT / "credits.py").read_text(encoding="utf-8"))

    def test_twelve_card_follow_up_costs_twenty_and_own_cards_cost_one(self):
        self.signup()
        uid = self._wallet(20)
        with mock.patch.object(app, "llm_generate", return_value=("AI deep follow", {})):
            code, data, _ = self.req("POST", "/api/reading", {**tcc.BASE, "cardCount": 12, "thread": PRIOR, "cost": 1})
        self.assertEqual(code, 200, data)
        self.assertEqual(data["charge"], {"kind": "paid", "charged": True, "cost": 20})
        self.assertEqual(len(data["tarot"]["cards"]), 12)
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 0)

        self._wallet(3)
        cards = [{"id": "cups-01", "reversed": True}]
        with mock.patch.object(app, "llm_generate", return_value=("AI own follow", {})) as llm:
            code, data, _ = self.req("POST", "/api/reading/own", {**tcc.BASE, "cards": cards, "thread": PRIOR})
        self.assertEqual(code, 200, data)
        self.assertEqual(data["charge"], {"kind": "paid", "charged": True})
        self.assertEqual(data["tarot"]["drawnBy"], "self")
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 2)
        self.assertEqual(llm.call_args.kwargs["prior"][0]["cards"][0]["name"], "คนโง่")

    def test_short_follow_up_is_not_priced_as_the_deep_reading(self):
        self.signup()
        uid = self._wallet(20)
        with mock.patch.object(app, "llm_generate", return_value=("AI short follow", {})):
            code, data, _ = self.req("POST", "/api/reading", {
                **tcc.BASE, "cardCount": 1, "thread": PRIOR, "cost": 20, "price": 20,
            })
        self.assertEqual(code, 200, data)
        self.assertEqual(len(data["tarot"]["cards"]), 1)
        self.assertEqual(data["charge"], {"kind": "paid", "charged": True})
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 19)

    def test_page_offers_follow_up_without_a_banner(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="follow-open"', html)
        self.assertIn('id="follow-cost"', html)
        self.assertIn('id="follow-pick"', html)
        self.assertIn('id="follow-status"', html)
        self.assertIn('id="thread-clear"', html)
        self.assertIn("parkPickers(true)", js)
        self.assertIn("shufflePick()", js)
        self.assertIn("followStatus.scrollIntoView({ behavior: \"smooth\", block: \"nearest\" });", js)
        self.assertIn("if (wasFollow) revealFollowTurn();", js)
        self.assertIn("result.hidden = true;", js[js.index("followStatus.hidden = false"):js.index("followStatus.hidden = false") + 280])
        self.assertIn('data-i18n="followOpen">ถามต่อ<', html)
        self.assertIn('followCost: "คำถามนี้ใช้ 1 คำถามจากแพ็กเกจ"', js)
        self.assertIn('followCostDeep: "คำถามนี้ใช้ 20 คำถามจากแพ็กเกจ"', js)
        self.assertIn('followFree: "คำถามนี้ใช้คำถามฟรี · ไม่หักคำถามจากแพ็กเกจ"', js)
        self.assertIn('followCost: "This question uses 1 purchased question"', js)
        self.assertIn("followCount: 1", js)
        self.assertIn("state.followCount = 1", js)
        self.assertIn("cardCount: follow ? state.followCount : state.cardCount", js)
        self.assertIn("moon.thread", js)
        self.assertNotIn("ประกาศ", html[html.index('id="follow"'):html.index('id="follow-send"')])

    def test_follow_up_question_box_is_cleared_when_a_result_is_shown(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        start = js.index("if (followForm) followForm.hidden = true;")
        self.assertIn('followBox.value = "";', js[start:start + 300])


    def test_follow_up_restores_original_background_and_rejects_bad_history(self):
        self.signup()
        self._wallet(5)
        seen = {}

        def fake(*args, **kwargs):
            seen["prior"] = kwargs.get("prior")
            seen["details"] = args
            seen["kwargs"] = kwargs
            return ("AI follow", {})

        thread = [{
            "question": "ORIGINAL-QUESTION",
            "answer": "ORIGINAL-ANSWER " + ("ยาว " * 200),
            "details": "ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น",
            "cards": [{"name": "คนโง่", "reversed": True}],
        }]
        for i in range(1, 6):
            thread.append({"question": f"F{i}", "answer": "คำตอบต่อ " * 80, "cards": [{"name": "ดวงดาว", "reversed": False}]})
        with mock.patch.object(app, "llm_generate", side_effect=fake):
            code, data, _ = self.req("POST", "/api/reading", {
                **tcc.BASE, "cardCount": 1, "details": "", "thread": thread,
            })
        self.assertEqual(code, 200, data)
        self.assertEqual(seen["prior"][0]["question"], "ORIGINAL-QUESTION")
        self.assertEqual(seen["prior"][0]["details"], "ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น")
        self.assertGreater(len(seen["prior"][0]["answer"]), 400)
        blob = " ".join(str(x) for x in seen["details"]) + " " + str(seen["kwargs"])
        self.assertIn("ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น", blob)

        code, data, _ = self.req("POST", "/api/reading", {**tcc.BASE, "thread": "bad"})
        self.assertEqual(code, 400, data)
        code, data, _ = self.req("POST", "/api/reading", {
            **tcc.BASE, "thread": [{"question": "q", "answer": "a" * (app.PRIOR_ANSWER_MAX + 1), "cards": []}],
        })
        self.assertEqual(code, 400, data)

    def test_browser_keeps_original_turn_full_answers_and_background(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("THREAD_MAX_FOLLOWS = 7", js)
        self.assertNotIn("THREAD_ANSWER = 400", js)
        self.assertNotIn("THREAD_TURNS = 4", js)
        self.assertIn("details: follow ? originalThreadDetails() : details", js)
        self.assertIn("pendingOriginalDetails = details", js)
        self.assertNotIn('details: follow ? "" : details', js)

    def test_seven_follow_ups_allowed_and_eighth_rejected_without_charge(self):
        self.signup()
        uid = self._wallet(10)
        thread = []
        with mock.patch.object(app, "llm_generate", return_value=("คำตอบเต็ม " * 150, {})) as llm:
            for i in range(8):
                body = {**tcc.BASE, "cardCount": 1, "question": f"คำถาม {i}",
                        "details": "รายละเอียดเดิม" if i == 0 else ""}
                if i:
                    body["thread"] = list(thread)
                code, data, _ = self.req("POST", "/api/reading", body)
                self.assertEqual(code, 200, data)
                if i:
                    self.assertEqual(llm.call_args.kwargs["prior"], thread)
                turn = {"question": body["question"], "answer": (f"เริ่ม {i} " + "คำตอบยาว " * 500).strip(),
                        "cards": [{"name": "ดวงดาว", "reversed": i % 2 == 0}]}
                if i == 0:
                    turn["details"] = "รายละเอียดเดิม"
                thread.append(turn)
            self.assertEqual(llm.call_count, 8)
            before = app.SERVICE.balance(uid)["credits"]
            for path, extra in (
                ("/api/reading", {"cardCount": 1}),
                ("/api/reading/own", {"cards": [{"id": "cups-01", "reversed": False}]}),
                ("/api/reading", {"cardCount": 1, "jobId": "limit-test-job-123456"}),
            ):
                code, data, _ = self.req("POST", path, {**tcc.BASE, **extra, "thread": thread})
                self.assertEqual(code, 400, data)
                self.assertIn("ครบ 7 คำถามต่อแล้ว", json.dumps(data, ensure_ascii=False))
                self.assertIn("7 follow-up", json.dumps(data, ensure_ascii=False))
            self.assertEqual(llm.call_count, 8)
            self.assertEqual(app.SERVICE.balance(uid)["credits"], before)

    def test_follow_up_notice_appears_once_above_the_button(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        section = html[html.index('<div class="follow" id="follow"'):html.index('<div id="follow-status"')]
        self.assertEqual(html.count('id="follow-limit-help"'), 1)
        self.assertEqual(html.count("เพื่อให้คำทำนายต่อเนื่องและแม่นยำ"), 1)
        self.assertLess(section.index('id="follow-limit-help"'), section.index('id="follow-open"'))
        self.assertIn("ถามต่อได้ 7 ครั้งต่อเรื่อง", section)
        form = html[html.index('<form id="follow-form"'):]
        form = form[:form.index("</form>")]
        self.assertNotIn('id="follow-limit-help"', form)
        self.assertIn('id="follow-limit"', section)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_follow_up_notice_counts_down_in_both_languages_for_all_reading_types(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync(process.argv[1],'utf8');
const store={},els={};
for(const id of ['follow-open','follow-form','follow-limit','follow-limit-help','follow-notice-count','thread-panel','thread-turns','result'])
 els[id]={hidden:false,textContent:'',innerHTML:''};
const ctx={state:{lang:'th'},escapeHtml:String,
 document:{getElementById:id=>els[id]||null},
 localStorage:{getItem:k=>k in store?store[k]:null,setItem:(k,v)=>store[k]=String(v),removeItem:k=>delete store[k]}};
vm.createContext(ctx);
vm.runInContext(src.slice(0,src.indexOf('function visitorId()'))+'\n'+src.slice(src.indexOf('function t()'),src.indexOf('function applyLang()')),ctx);
vm.runInContext(src.slice(src.indexOf('const THREAD_KEY ='),src.indexOf('function followSpend()')),ctx);
const types=[
 {cards:1,mode:'draw'}, {cards:1,mode:'own'}, {cards:10,mode:'draw'}, {cards:12,mode:'draw'}
];
for(const type of types){
 for(let i=0;i<=7;i++){
   const cards=Array.from({length:type.cards},()=>({nameTh:'ดวงดาว',nameEn:'The Star',reversed:false}));
   ctx.rememberReading({deck:'tarot',mode:type.mode,question:'q'+i,reading:'a'+i,followCount:i,tarot:{cards}},i>0);
   for(const lang of ['th','en']){
     ctx.state.lang=lang;
     ctx.renderThread();
     if(i===7){
       assert.strictEqual(els['follow-limit-help'].hidden,true);
       assert.strictEqual(els['follow-open'].hidden,true);
       assert.strictEqual(els['follow-limit'].hidden,false);
       assert.strictEqual(els['follow-limit'].textContent,ctx.t().followLimit);
     }else{
       assert.strictEqual(els['follow-limit-help'].hidden,false);
       assert.strictEqual(els['follow-open'].hidden,false);
       assert.strictEqual(els['follow-limit'].hidden,true);
       const left=7-i;
       const expected=lang==='th'
         ? (i===0?'ถามต่อได้ 7 ครั้งต่อเรื่อง':left===1?'คำถามต่อสุดท้ายของเรื่องนี้':'เหลืออีก '+left+' ครั้ง')
         : (i===0?'You can ask up to 7 follow-ups per reading':left===1?'Last follow-up for this reading':left+' left');
       assert.strictEqual(els['follow-notice-count'].textContent,expected);
     }
   }
 }
}
"""
        result = subprocess.run(["node", "-e", script, str(ROOT / "static" / "app.js")], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_server_counts_follow_ups_when_old_client_sends_only_recent_turns(self):
        self.signup()
        uid = self._wallet(200)
        history = []
        calls = []

        def fake(*args, **kwargs):
            calls.append(1)
            return (f"คำตอบเฉพาะของครั้งที่ {len(calls)} " + "สิ่งดี ๆ กำลังจะมาถึง " * 80, {})

        with mock.patch.object(app, "llm_generate", side_effect=fake):
            for i in range(8):
                body = {**tcc.BASE, "cardCount": 1, "question": f"คำถามเกี่ยวกับเรื่องนี้ {i}"}
                path = "/api/reading"
                if i:
                    body["thread"] = [
                        {"question": t["question"][:200], "answer": t["answer"][:400], "cards": t["cards"]}
                        for t in history[-4:]
                    ]
                if i == 2:
                    body["cardCount"] = 12
                if i == 3:
                    path = "/api/reading/own"
                    body["cards"] = [{"id": "cups-01", "reversed": False}]
                code, data, _ = self.req("POST", path, body)
                self.assertEqual(code, 200, data)
                self.assertEqual(data["followCount"], i)
                history.append({
                    "question": body["question"],
                    "answer": data["reading"],
                    "cards": [{"name": "ดวงดาว", "reversed": False}],
                })

            before = app.SERVICE.balance(uid)["credits"]
            short = [dict(history[-1], answer=history[-1]["answer"][:400])]
            for path, extra, thread in (
                ("/api/reading", {"cardCount": 1}, short),
                ("/api/reading", {"cardCount": 12}, [history[0]]),
                ("/api/reading/own", {"cards": [{"id": "cups-01", "reversed": False}]}, short),
                ("/api/reading", {"cardCount": 1, "jobId": "stale-client-job-123456789"}, short),
            ):
                code, data, _ = self.req("POST", path, {**tcc.BASE, **extra, "thread": thread})
                self.assertEqual(code, 400, data)
                self.assertIn("7 follow-up", data["error"])
            self.assertEqual(len(calls), 8)
            self.assertEqual(app.SERVICE.balance(uid)["credits"], before)

            # A new reading starts a separate conversation.
            code, data, _ = self.req("POST", "/api/reading", {**tcc.BASE, "cardCount": 1, "question": "เรื่องใหม่"})
            self.assertEqual(code, 200, data)
            self.assertEqual(data["followCount"], 0)

    def test_failed_follow_up_does_not_consume_the_limit(self):
        self.signup()
        uid = self._wallet(10)
        history = [{"question": f"q{i}", "answer": f"a{i}", "cards": []} for i in range(7)]
        with mock.patch.object(app, "generate_reading", side_effect=RuntimeError("failed")):
            with self.assertRaises(RuntimeError):
                app.paid_reading({**tcc.BASE, "cardCount": 1, "thread": history}, uid)
        with mock.patch.object(app, "llm_generate", return_value=("คำตอบใหม่", {})):
            code, data, _ = self.req("POST", "/api/reading", {**tcc.BASE, "cardCount": 1, "thread": history})
        self.assertEqual(code, 200, data)
        self.assertEqual(data["followCount"], 7)

    def test_index_uses_content_hashes_for_app_and_styles(self):
        html = app.index_html().decode("utf-8")
        for name in ("app.js", "styles.css"):
            self.assertIn(f'/{name}?v={app.asset_version(name)}"', html)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_browser_limit_survives_failed_storage_and_restored_counts(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync(process.argv[1],'utf8');
function setup(failWrites){
 const store={},els={};
 for(const id of ['follow-open','follow-form','follow-limit','thread-panel','thread-turns','result'])
   els[id]={hidden:false,textContent:'',innerHTML:''};
 const ctx={state:{lang:'th'},escapeHtml:String,t:()=>({followLimit:'limit'}),
 document:{getElementById:id=>els[id]||null},
 localStorage:{getItem:k=>k in store?store[k]:null,
 setItem:(k,v)=>{if(failWrites&&k in store)throw new Error('full');store[k]=String(v);},
 removeItem:k=>delete store[k]}};
 vm.createContext(ctx);
 vm.runInContext(src.slice(src.indexOf('const THREAD_KEY ='),src.indexOf('function followSpend()')),ctx);
 return {ctx,store,els};
}
{
 const {ctx,store,els}=setup(false);
 const turns=Array.from({length:7},(_,i)=>({question:'q'+i,answer:'a'+i,cards:[]}));
 store['moon.thread']=JSON.stringify({turns});
 ctx.renderThread();
 assert.strictEqual(els['follow-open'].hidden,false);
 ctx.rememberReading({deck:'tarot',mode:'own',question:'q7',reading:'a7',followCount:7,tarot:{cards:[]}},true);
 assert.strictEqual(els['follow-open'].hidden,true);
 assert.strictEqual(els['follow-form'].hidden,true);
 vm.runInContext('memoryThread=null',ctx);
 ctx.renderThread();
 assert.strictEqual(els['follow-limit'].hidden,false);
 store['moon.thread']=JSON.stringify({turns:turns.slice(-2),followCount:7});
 ctx.renderThread();
 assert.strictEqual(els['follow-open'].hidden,true);
}
{
 const {ctx,els}=setup(true);
 for(let i=0;i<=7;i++)ctx.rememberReading({deck:'tarot',question:'q'+i,reading:'a'+i,tarot:{cards:[]}},i>0);
 assert.strictEqual(ctx.priorPayload().length,8);
 assert.strictEqual(els['follow-open'].hidden,true);
}
"""
        result = subprocess.run(["node", "-e", script, str(ROOT / "static" / "app.js")], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)


    def test_all_prompts_use_names_given_by_customer_without_inventing_any(self):
        cards = tarot.draw(3)
        prior = [{
            "question": "ต้นจะกลับมาคุยกับฉันไหม",
            "details": "ต้นเป็นเพื่อนร่วมงานที่ร้านกาแฟ",
            "answer": "ต้นยังลังเลค่ะ",
            "cards": [],
        }]
        builders = [
            (app.build_prompt, cards),
            (app.build_own_prompt, cards[:1]),
            (app.build_oracle_prompt, cards[:1]),
            (app.build_deep_prompt, tarot.draw(12)),
        ]
        for builder, drawn in builders:
            with self.subTest(builder=builder.__name__):
                initial = builder("มิ้นท์", "", "ต้นจะกลับมาคุยกับฉันไหม", "th", drawn)[1]
                self.assertIn("Address the customer by the name they gave (มิ้นท์)", initial)
                self.assertIn("specific names, nicknames, or pseudonyms the customer gave", initial)
                self.assertIn("If no name was given for someone, do not invent one", initial)

                follow = builder("มิ้นท์", "", "แล้วเขาคิดอย่างไร", "th", drawn,
                                 details=prior[0]["details"], prior=prior)[1]
                self.assertIn("especially the original question and the original background", follow)
                self.assertIn("rather than vague pronouns", follow)
                self.assertIn("continuation of the same story", follow)
                self.assertIn("Never invent a name or detail the customer did not give", follow)
                self.assertIn("ต้นจะกลับมาคุยกับฉันไหม", follow)


    def test_prompts_distinguish_asker_from_subject_and_require_honesty(self):
        cards = tarot.draw(3)
        prior = [{"question": "ต้นจะได้งานไหม", "answer": "ต้นยังต้องรอค่ะ", "cards": []}]
        builders = [
            (app.build_prompt, cards),
            (app.build_own_prompt, cards[:1]),
            (app.build_oracle_prompt, cards[:1]),
            (app.build_deep_prompt, tarot.draw(12)),
        ]
        for builder, drawn in builders:
            for history in (None, prior):
                with self.subTest(builder=builder.__name__, follow=bool(history)):
                    user = builder("บีม", "", "ต้นจะได้งานไหม", "th", drawn, prior=history)[1]
                    self.assertIn("The customer's own name (บีม), taken from the name field, identifies the person asking", user)
                    self.assertIn("read the cards as being about that other person", user)
                    self.assertIn("Never merge the asker and the subject", user)
                    self.assertIn("If the question is about the relationship between the asker and another person", user)
                    self.assertIn("Base the answer's direction only on the cards actually drawn", user)
                    self.assertIn("Do not flatter the customer, sugar-coat the reading, or tell them what they may want to hear", user)
                    self.assertIn("If the cards are negative, state that kindly but honestly and clearly", user)
                    self.assertIn("ต้นจะได้งานไหม", user)


if __name__ == "__main__":
    unittest.main()
