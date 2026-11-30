"""Kiểm thử loc_gemini (không gọi mạng).

  python -I -m unittest discover -s drlizzi-radar/radar     (chạy từ thư mục dự án)
  python -I -m unittest discover -s radar                   (chạy từ drlizzi-radar)
"""
import io, json, os, shutil, subprocess, sys, tempfile, unittest, urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import loc_gemini as lg  # noqa: E402

GEN = HERE.parent.parent / "thu-vien" / "kiem-thu" / "xuat-format-specs.mjs"  # có khi chạy trong thư mục dự án


def http_error(code, body=b'{"error":{"code":429,"status":"RESOURCE_EXHAUSTED"}}'):
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(body))


class FakeResp:
    def __init__(self, obj):
        self.data = json.dumps(obj).encode()

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


XH_BLOCK = """DANH SÁCH
Tên video: Hoạt chất trị mụn | Xếp theo: hiệu quả và an toàn
Benzoyl peroxide | Diệt khuẩn mụn, rẻ | AAD 2024
Tràm trà | Bằng chứng yếu
Adapalene* | Thông lỗ chân lông, dùng lâu dài | AAD 2024
Chốt: Bạn xếp tràm trà ở hạng nào?"""


def grounded(text, chunks=(), supports=()):
    return {"candidates": [{"content": {"parts": [{"text": text}]},
                            "groundingMetadata": {"groundingChunks": list(chunks), "groundingSupports": list(supports)}}]}


IDEA = {"idea": "Xếp hạng hoạt chất trị mụn", "why": "x", "fmt": "danh-sach", "group": "mun-seo",
        "services": [], "topic": "Mụn, sẹo", "priority": 0, "links": [], "source": "YouTube VN", "format": "Tier list"}


class Base(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"GEMINI_API_KEY": "khoa-gia", "FORM_SEARCH": "1"})
        self.env.start()
        self.sleep = mock.patch.object(lg.time, "sleep", lambda s: None)
        self.sleep.start()

    def tearDown(self):
        self.env.stop(); self.sleep.stop()


class TestSpecs(Base):
    def test_specs_loaded(self):
        self.assertEqual(lg.FMT_IDS, ["giai-thich", "danh-sach", "so-sanh", "dung-sai", "boc-trend", "hau-truong"])
        self.assertEqual(len(lg.GROUP_IDS), 6)
        self.assertEqual(lg.SCHEMA["properties"]["ideas"]["items"]["properties"]["fmtSug"]["items"]["properties"]["id"]["enum"], lg.FMT_IDS)
        self.assertEqual(lg.SCHEMA["properties"]["ideas"]["items"]["properties"]["group"]["enum"], lg.GROUP_IDS)
        self.assertEqual(lg.SCHEMA["properties"]["ideas"]["items"]["properties"]["services"]["items"]["enum"],
                         [s["id"] for s in lg.SPECS["services"]])

    def test_norm_fmt_same_as_page(self):
        for a, b in [["FACTCHECK", "boc-trend"], ["Factcheck", "boc-trend"], ["Duet / Reaction", "boc-trend"], ["Myth hay fact", "dung-sai"],
                     ["Đúng/Sai cử chỉ", "dung-sai"], ["Playbook", "giai-thich"], ["SORTER", "so-sanh"], ["Chấm điểm /10", "danh-sach"],
                     ["Tier list S/A/B/C", "danh-sach"], ["Top 3 / Top 5", "danh-sach"], ["Sẽ dùng / Không bao giờ", "danh-sach"],
                     ["xep-hang", "danh-sach"], ["gat-lac", "dung-sai"], ["a-hay-b", "so-sanh"], ["kieu-nao", "so-sanh"],
                     ["tra-loi-bl", "giai-thich"], ["cach-xu-ly", "giai-thich"], ["hoi-nhanh", "danh-sach"], ["top-3", "danh-sach"],
                     ["Hỏi – chỉ đáp án", "danh-sach"], ["Hậu trường liệu trình", "hau-truong"], ["Chọn 1 trong 2", "so-sanh"],
                     ["Trả lời bình luận", "giai-thich"], ["EXPLAINER", "giai-thich"], ["Kể case", ""], ["", ""]]:
            self.assertEqual(lg.norm_fmt(a), b, a)

    def test_prompt_lists_formats_and_groups(self):
        p = lg.build_prompt({"videos": [], "trends": [], "questions": []}, [])
        for f in lg.SPECS["formats"]:
            self.assertIn(f["id"], p); self.assertIn(f["line"], p)
        for g in lg.SPECS["groups"]:
            self.assertIn(g["id"], p)

    def test_clean_idea(self):
        i = lg.clean_idea({"idea": "x", "format": "Tier list", "fmt": "khong-co", "group": "mun-seo", "sub": "nam",
                           "services": ["laser", "spa", "laser"]})
        self.assertEqual((i["fmt"], i["group"], "sub" in i, i["services"]), ("danh-sach", "mun-seo", False, ["laser"]))
        a = lg.clean_idea({"idea": "z", "fmtSug": [{"id": "dung-sai", "pct": 45}, {"id": "la", "pct": 90}, {"id": "danh-sach", "pct": 55}]})
        self.assertEqual((a["fmt"], [x["id"] for x in a["fmtSug"]]), ("", ["danh-sach", "dung-sai"]))
        b = lg.clean_idea({"idea": "t", "fmtSug": [{"id": "danh-sach", "pct": 80}]})
        self.assertEqual((b["fmt"], b["format"]), ("danh-sach", "Danh sách"))
        j = lg.clean_idea({"idea": "y", "fmt": "danh-sach", "format": ""})
        self.assertEqual((j["format"], j["group"], j["services"]), ("Danh sách", "", []))

    def test_boc_trend_needs_clip_link(self):
        link = ["https://www.tiktok.com/@a/video/1"]
        # có link clip: giữ Bóc trend
        k = lg.clean_idea({"idea": "a", "links": link, "fmtSug": [{"id": "boc-trend", "pct": 85}]})
        self.assertEqual(k["fmt"], "boc-trend")
        # không link, Bóc trend đứng đầu: bỏ, giữ format còn lại (dưới 70% nên để bác sĩ chọn)
        a = lg.clean_idea({"idea": "b", "links": [], "fmtSug": [{"id": "boc-trend", "pct": 60}, {"id": "giai-thich", "pct": 40}]})
        self.assertEqual((a["fmt"], a["fmtSug"], a["format"]), ("", [{"id": "giai-thich", "pct": 40}], "Giải thích"))
        # không link, Bóc trend đứng thứ hai: chỉ bỏ mục đó
        b = lg.clean_idea({"idea": "c", "links": [], "fmtSug": [{"id": "dung-sai", "pct": 75}, {"id": "boc-trend", "pct": 25}]})
        self.assertEqual((b["fmt"], [x["id"] for x in b["fmtSug"]]), ("dung-sai", ["dung-sai"]))
        # không link, chỉ có Bóc trend: không gán format, không để lại chữ "Bóc trend"
        c = lg.clean_idea({"idea": "d", "links": [], "fmtSug": [{"id": "boc-trend", "pct": 90}], "format": "Bóc trend"})
        self.assertEqual((c["fmt"], c["format"], "fmtSug" in c), ("", "", False))
        # không link, kiểu cũ chỉ có tên format (Factcheck = Bóc trend)
        d = lg.clean_idea({"idea": "e", "format": "Factcheck"})
        self.assertEqual((d["fmt"], d["format"]), ("", ""))
        e = lg.clean_idea({"idea": "f", "links": link, "format": "Factcheck"})
        self.assertEqual(e["fmt"], "boc-trend")

    def test_boc_trend_needs_short_clip(self):
        vids = [{"src": "youtube", "url": "https://y/short", "dur": 50}, {"src": "youtube", "url": "https://y/long", "dur": 900},
                {"src": "youtube", "url": "https://y/nodur"}, {"src": "tiktok", "url": "https://t/1"}]
        clips = lg.short_clips(vids)
        self.assertEqual(clips, {"https://y/short", "https://t/1"})
        sug = [{"id": "boc-trend", "pct": 80}]
        # link video dài (ví dụ "Minoxidil cho nam và nữ…" dẫn tới video giải thích): không phải Bóc trend
        self.assertEqual(lg.clean_idea({"idea": "a", "links": ["https://y/long"], "fmtSug": list(sug)}, clips)["fmt"], "")
        self.assertEqual(lg.clean_idea({"idea": "b", "links": ["https://y/nodur"], "fmtSug": list(sug)}, clips)["fmt"], "")
        self.assertEqual(lg.clean_idea({"idea": "c", "links": ["https://y/long", "https://y/short"], "fmtSug": list(sug)}, clips)["fmt"], "boc-trend")
        self.assertEqual(lg.clean_idea({"idea": "d", "links": ["https://t/1"], "fmtSug": list(sug)}, clips)["fmt"], "boc-trend")
        # kiểu cũ: fmt hợp lệ khác không bị xóa vì chữ format cũ
        k = lg.clean_idea({"idea": "e", "fmt": "giai-thich", "format": "Factcheck"}, clips)
        self.assertEqual(k["fmt"], "giai-thich")

    def test_iso_dur(self):
        import quet
        self.assertEqual([quet.iso_dur(x) for x in ["PT45S", "PT1M5S", "PT1H2M3S", "P1DT1S", "P0D", "", "abc"]],
                         [45, 65, 3723, 86401, 0, 0, 0])

    def test_prompt_boc_trend_rule(self):
        p = lg.build_prompt({"videos": [], "trends": [], "questions": []}, [])
        self.assertIn("Chỉ chấm boc-trend khi", p)


class TestFormResearch(Base):
    def test_429_returns_none(self):
        with mock.patch.object(lg.urllib.request, "urlopen", side_effect=http_error(429)) as m:
            self.assertIsNone(lg.form_research(IDEA))
        self.assertEqual(m.call_count, 1)  # không thử lại, giữ hạn mức miễn phí

    def test_other_errors_return_none(self):
        for err in (http_error(400, b'{"error":{"message":"Search Grounding is not supported"}}'), http_error(500),
                    lg.urllib.error.URLError("x"), TimeoutError()):
            with mock.patch.object(lg.urllib.request, "urlopen", side_effect=err):
                self.assertIsNone(lg.form_research(IDEA))
        for bad in ({}, {"candidates": []}, grounded("Không có khối nào ở đây.")):
            with mock.patch.object(lg.urllib.request, "urlopen", return_value=FakeResp(bad)):
                self.assertIsNone(lg.form_research(IDEA))

    def test_form_search_off(self):
        with mock.patch.dict(os.environ, {"FORM_SEARCH": "0"}), \
                mock.patch.object(lg.urllib.request, "urlopen") as m:
            self.assertIsNone(lg.form_research(IDEA))
        m.assert_not_called()

    def test_no_fmt_no_call(self):
        with mock.patch.object(lg.urllib.request, "urlopen") as m:
            self.assertIsNone(lg.form_research({**IDEA, "fmt": ""}))
        m.assert_not_called()

    def test_returns_exact_block(self):
        with mock.patch.object(lg.urllib.request, "urlopen", return_value=FakeResp(grounded(XH_BLOCK))) as m:
            self.assertEqual(lg.form_research(IDEA), XH_BLOCK)
        body = json.loads(m.call_args[0][0].data)
        self.assertEqual(body["tools"], [{"google_search": {}}])
        self.assertNotIn("responseSchema", body.get("generationConfig", {}))
        self.assertNotIn("responseMimeType", body.get("generationConfig", {}))
        self.assertNotIn("khoa-gia", m.call_args[0][0].full_url)
        prompt = body["contents"][0]["parts"][0]["text"]
        for s in ("DANH SÁCH", "Tên video", "Xếp theo", "Mục", "Lời ngắn", "Chốt:"):
            self.assertIn(s, prompt)

    def test_extracts_block_from_chatter(self):
        txt = "Đây là kết quả:\n```\n**DANH SÁCH**\n" + XH_BLOCK.split("\n", 1)[1] + "\n```\nCần gì thêm cứ hỏi."
        with mock.patch.object(lg.urllib.request, "urlopen", return_value=FakeResp(grounded(txt))):
            self.assertEqual(lg.form_research(IDEA), XH_BLOCK)

    def test_grounding_links(self):
        chunks = [{"web": {"uri": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AAA", "title": "aad.org"}},
                  {"web": {"uri": "https://example.com/b|c", "title": "example.com"}},
                  {"web": {"uri": "https://pubmed.ncbi.nlm.nih.gov/1/", "title": "pubmed.ncbi.nlm.nih.gov"}}]
        supports = [{"segment": {"text": "Bằng chứng yếu"}, "groundingChunkIndices": [1]},
                    {"segment": {"text": "Thông lỗ chân lông, dùng lâu dài"}, "groundingChunkIndices": [0, 1]}]
        out = lg.form_research_raw(IDEA, grounded(XH_BLOCK, chunks, supports))
        lines = out.split("\n")
        self.assertEqual(lines[3], "Tràm trà | Bằng chứng yếu | example.com https://example.com/b/c")
        self.assertTrue(lines[4].startswith("Adapalene* | Thông lỗ chân lông, dùng lâu dài | AAD 2024 | aad.org https://vertexaisearch"))
        self.assertEqual(lines[5], "Chốt: Bạn xếp tràm trà ở hạng nào?")
        self.assertEqual(lines[6], "Nguồn: pubmed.ncbi.nlm.nih.gov https://pubmed.ncbi.nlm.nih.gov/1/")
        self.parseable(out, 3, True)

    def parseable(self, block, n_units, has_links):
        if not GEN.exists() or not shutil.which("node"):
            self.skipTest("không có node hoặc trang (chạy trong repo radar riêng)")
        r = subprocess.run(["node", str(GEN), "--parse", "danh-sach"], input=block, capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        p = json.loads(r.stdout)
        self.assertEqual(p["fmt"], "danh-sach"); self.assertEqual(len(p["units"]), n_units); self.assertTrue(p["end"])
        self.assertEqual(p["head"]["criteria"], "hiệu quả và an toàn")
        if has_links:
            self.assertIn("https://vertexaisearch", p["units"][2]["src"])
            self.assertIn("https://example.com/b/c", p["units"][1]["src"])
            self.assertTrue(p["units"][2].get("star"))

    def test_missing_column_padding(self):
        idea = {**IDEA, "fmt": "giai-thich"}
        blk = "GIẢI THÍCH\nCâu hỏi: Da dầu có cần kem dưỡng không? | Trả lời ngắn: Có\nDa dầu vẫn thiếu nước |\nChốt: Bạn dùng kem gì?"
        chunks = [{"web": {"uri": "https://a.vn/x", "title": "a.vn"}}]
        supports = [{"segment": {"text": "Da dầu vẫn thiếu nước"}, "groundingChunkIndices": [0]}]
        out = lg.form_research_raw(idea, grounded(blk, chunks, supports))
        self.assertEqual(out.split("\n")[2], "Da dầu vẫn thiếu nước |  | a.vn https://a.vn/x")


class TestBatch(Base):
    def ideas(self, n):
        return [{**IDEA, "idea": f"Ý {k}", "fmt": lg.FMT_IDS[k % len(lg.FMT_IDS)], "priority": k % 3} for k in range(n)]

    def test_max_five_calls(self):
        ideas = self.ideas(8)
        with mock.patch.object(lg.urllib.request, "urlopen", return_value=FakeResp(grounded(XH_BLOCK))) as m:
            lg.add_form_blocks(ideas)
        self.assertEqual(m.call_count, 5)

    def test_danh_sach_first(self):
        ideas = self.ideas(12)
        order = []
        with mock.patch.object(lg, "form_research", side_effect=lambda i: order.append(i["fmt"]) or None):
            lg.add_form_blocks(ideas)
        self.assertEqual(order[0], "danh-sach")

    def test_stop_after_first_429(self):
        with mock.patch.object(lg.urllib.request, "urlopen", side_effect=http_error(429)) as m:
            lg.add_form_blocks(self.ideas(8))
        self.assertEqual(m.call_count, 1)

    def test_off_zero_calls(self):
        with mock.patch.dict(os.environ, {"FORM_SEARCH": "0"}), mock.patch.object(lg.urllib.request, "urlopen") as m:
            lg.add_form_blocks(self.ideas(8))
        m.assert_not_called()


def make_root():
    d = Path(tempfile.mkdtemp(prefix="radar-test-"))
    (d / "out").mkdir()
    vids = [{"id": f"v{k}", "src": "youtube", "title": f"Video thử {k}", "url": f"https://youtu.be/v{k}", "views": 1000,
             "views_per_day": 100 + k, "dur": 40 if k == 0 else 600} for k in range(4)]
    (d / "out" / "ung-vien.json").write_text(json.dumps({"date": "2026-11-30", "videos": vids, "trends": [], "questions": []}),
                                             encoding="utf-8")
    (d / "out" / "state-moi.json").write_text("{}", encoding="utf-8")
    return d


class TestMain(Base):
    def setUp(self):
        super().setUp()
        self.root = make_root()

    def tearDown(self):
        super().tearDown()
        shutil.rmtree(self.root, ignore_errors=True)

    def read(self):
        return json.loads((self.root / "y-tuong" / "moi-nhat.json").read_text(encoding="utf-8"))

    def test_dry(self):
        with mock.patch.object(lg.urllib.request, "urlopen") as m, mock.patch("sys.stdout", io.StringIO()):
            lg.main(root=self.root, dry=True)
        m.assert_not_called()
        out = self.read()
        self.assertEqual(len(out["ideas"]), 4)
        for i in out["ideas"]:
            self.assertIn(i["fmt"], lg.FMT_IDS)
            self.assertIn(i["group"], lg.GROUP_IDS)
            self.assertIsInstance(i["services"], list)
            self.assertIn("topic", i)
        self.assertTrue(any(i["services"] for i in out["ideas"]))

    def test_429_program_continues(self):
        ideas = [{**IDEA, "idea": "Ý thật", "links": ["https://youtu.be/v1"]},
                 {**IDEA, "idea": "Ý hai", "fmt": "top-3", "links": []}]
        with mock.patch.object(lg, "gemini", return_value={"ideas": ideas}), \
                mock.patch.object(lg.urllib.request, "urlopen", side_effect=http_error(429)), \
                mock.patch("sys.stdout", io.StringIO()):
            lg.main(root=self.root, dry=False)
        out = self.read()
        self.assertEqual(out["status"], "da-loc")
        self.assertEqual([i["idea"] for i in out["ideas"]], ["Ý thật", "Ý hai"])
        self.assertTrue(all("form_block" not in i for i in out["ideas"]))
        self.assertTrue((self.root / "state" / "da-thay.json").exists())

    def test_form_block_written(self):
        ideas = [{**IDEA, "idea": "Ý thật"}]
        with mock.patch.object(lg, "gemini", return_value={"ideas": ideas}), \
                mock.patch.object(lg.urllib.request, "urlopen", return_value=FakeResp(grounded(XH_BLOCK))), \
                mock.patch("sys.stdout", io.StringIO()):
            lg.main(root=self.root, dry=False)
        out = self.read()
        self.assertEqual(out["ideas"][0]["form_block"], XH_BLOCK)
        self.assertIn("DANH SÁCH", (self.root / "y-tuong" / "moi-nhat.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
