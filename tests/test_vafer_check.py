"""Offline tests for skills/research/scripts/vafer_check.py."""

from __future__ import annotations

import email.message
import io
import shutil
import sys
import tempfile
import unittest
import urllib.error
from decimal import Decimal
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL_DIR = REPOSITORY / "skills" / "research"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
import vafer_check as vc  # noqa: E402

URL1 = "https://www.epdk.gov.tr/tarifeler"
URL2 = "https://example.org/report/"
PROSE = "".join(f"<p>Paragraph {i}: the regulator published the full tariff table and the explanatory notes today.</p>"
                for i in range(3))


def values(text):
    """First reading of every number in text."""
    return [n.cands[0][0] for n in vc.numbers(text)]


class RunCase(unittest.TestCase):
    """Builds a throwaway run folder."""

    def setUp(self):
        self.run = Path(tempfile.mkdtemp(prefix="vafer-run-"))
        (self.run / "notes").mkdir()
        (self.run / "pages").mkdir()

    def tearDown(self):
        shutil.rmtree(self.run, ignore_errors=True)

    def note(self, text, name="a.md", encoding="utf-8"):
        (self.run / "notes" / name).write_bytes(text.encode(encoding))

    def page(self, url, text):
        name = f"p{len(list((self.run / 'pages').glob('*.txt')))}.txt"
        (self.run / "pages" / name).write_text(f"URL: {url}\nFetched: x\nCharset: utf-8\nSHA256: 0\n\n{text}",
                                               encoding="utf-8")
        with open(self.run / "pages" / "index.tsv", "a", encoding="utf-8") as fh:
            fh.write(f"{url}\t{name}\tok\t2026-10-28\n")

    def report(self, body, sources=((1, URL1),), heading="## Sources"):
        entries = "\n".join(f"[{n}] Title {n}. {u}" for n, u in sources)
        (self.run / "report.md").write_text(f"# Report\n\n{body}\n\n{heading}\n\n{entries}\n", encoding="utf-8")

    def kinds(self):
        return [f["kind"] for f in self.result["flags"]]

    def check(self):
        self.result = vc.check(self.run)
        return self.result


class NumberTests(unittest.TestCase):
    def test_uppercase_turkish_scale_words_and_huge_numbers(self):
        self.assertEqual(values("4 BİN 472"), [Decimal(4472)])
        self.assertEqual(values("12,3 MİLYON"), [Decimal(12300000)])
        self.assertFalse(vc.rounds_to(Decimal("1e40"), Decimal(3), 30))

    def test_turkish_and_english_formats(self):
        self.assertEqual(values("1.234,5"), [Decimal("1234.5")])
        self.assertEqual(values("1,234.5"), [Decimal("1234.5")])
        self.assertEqual(values("1 234,5 лв"), [Decimal("1234.5")])
        self.assertEqual(values("1 234,5 €"), [Decimal("1234.5")])
        self.assertEqual(values("%5 and 5% and % 5"), [Decimal(5)] * 3)
        self.assertEqual(values("₺2,61 and −3,2"), [Decimal("2.61"), Decimal("-3.2")])
        self.assertEqual(values("12.500.000 TL"), [Decimal(12500000)])

    def test_citation_marker_is_not_a_number(self):
        self.assertEqual(values("started in 2012 [12] and [3–5]"), [Decimal(2012)])

    def test_written_out_numbers(self):
        self.assertEqual(values("4 bin 472 ve bin 550"), [Decimal(4472), Decimal(1550)])
        self.assertEqual(values("12,3 milyon; 2,5 milyar; yüz bin"),
                         [Decimal(12300000), Decimal(2500000000), Decimal(100000)])
        self.assertEqual(values("1.2 million and 3 thousand"), [Decimal(1200000), Decimal(3000)])
        self.assertEqual(values("5 bina, the bin"), [Decimal(5)])

    def test_figures_next_to_cjk_text(self):
        self.assertEqual(values("从2024年的3.6GWh"), [Decimal(2024), Decimal("3.6")])
        self.assertEqual(values("令和5年 와 2024년"), [Decimal(5), Decimal(2024)])
        self.assertEqual(values("abc12 x3 β4 д5"), [])  # Latin, Greek and Cyrillic letters still block


class SentenceTests(unittest.TestCase):
    def test_abbreviations_and_roman_numerals_do_not_split(self):
        line = ("II. Abdülhamid tahta çıktı. I. Mahmud, I. Derece, S. Sayısı, Dr. Ahmet, vb. Diğer, bkz. Ek, "
                "yy. Sonu, M.Ö. 300 ve s. 45 dahil. Son cümle.")
        self.assertEqual(len(vc.sentences([line])), 3, vc.sentences([line]))

    def test_period_before_digit_never_splits(self):
        line = "See Cmd. 1478 and No. 7596, s. 45. Ayrıca Prof. Ahmet, Doç. Ali, çev. Veli, vol. 2 geldi. Son."
        self.assertEqual(len(vc.sentences([line])), 3, vc.sentences([line]))

    def test_footnote_markers_end_sentence(self):
        line = "First ends here.³ Second ends.¹² Third ends.[^3] Fourth."
        self.assertEqual(vc.sentences([line]), ["First ends here.³", "Second ends.¹²", "Third ends.[^3]", "Fourth."])


class CheckTests(RunCase):
    def test_percent_does_not_match_larger_percent(self):
        self.note(f'- Rate — "the rate is 25%" {URL1} (opened 2026-10-28; primary)\n')
        self.report("The rate is 5% [1].")
        self.check()
        self.assertEqual(self.kinds(), ["number-mismatch"])

    def test_cited_12_does_not_match_2012(self):
        self.page(URL1, "The program began in 2012.")
        self.report("It reached 12 cities [1].")
        self.check()
        self.assertIn("number-mismatch", self.kinds())

    def test_table_row_receipt_and_rounding(self):
        self.note(f'- Tariff — "Mesken | 2,61 TL/kWh | 2026-10" {URL1}/ (opened 2026-10-28; primary)\n')
        self.report("Mesken tarifesi 2,61 TL/kWh [1]. Yaklaşık 2,6 TL [1].\n\nSource check: pending")
        result = self.check()
        self.assertEqual(self.kinds(), [])
        self.assertEqual((result["matched"], result["figures"]), (2, 2))

    def test_equation_correct_and_wrong(self):
        self.page(URL1, "Mesken | 2,61 TL/kWh | 2026-10")
        self.report("Fatura: 230 kWh × 2,61 TL/kWh [1] = 600,3 TL.\n\nYanlış: 230 kWh × 2,61 TL/kWh [1] = 650 TL.")
        result = self.check()
        self.assertEqual((result["eq_ok"], result["eq_bad"]), (1, 1))
        self.assertEqual(self.kinds(), ["equation-wrong"])
        self.assertEqual(result["matched"], 2)

    def test_quotes_exact_near_missing(self):
        self.page(URL1, "Kurul, İSTANBUL bölgesinde tarifeyi değiştirdi ve yeni dönem başladı.")
        self.report('Kurul “tarifeyi değiştirdi ve yeni dönem” dedi [1]. '
                    'Metin: "İstanbul bölgesinde tarifeyi değiştirdi" [1]. '
                    'Ayrıca "fiyatlar hiç değişmeyecek dedi" [1].')
        self.check()
        self.assertEqual(self.kinds(), ["quote-near", "quote-mismatch"])

    def test_dangling_and_unused(self):
        self.page(URL1, "nothing numeric")
        self.page(URL2, "nothing numeric")
        self.report("See the tariff [1; 7].", sources=((1, URL1), (2, URL2)))
        self.check()
        self.assertEqual(sorted(self.kinds()), ["dangling", "unused"])

    def test_kaynaklar_heading_and_url_normalization(self):
        self.page("http://epdk.gov.tr/tarifeler?utm_source=x#top", "Fiyat 2,61 TL")
        self.report("Fiyat 2,61 TL [1].", heading="### Kaynakça")
        result = self.check()
        self.assertEqual(self.kinds(), [])
        self.assertEqual(result["matched"], 1)

    def test_label_leak(self):
        self.page(URL1, "x")
        self.report("This part is PARTIAL [GAP] per the researcher [1].")
        self.check()
        self.assertEqual(self.kinds().count("label-leak"), 3)

    def test_uncited_number(self):
        self.page(URL1, "Fiyat 2,61 TL")
        self.report("Fiyat 2,61 TL [1]. Hane sayısı 4.500 oldu. In 2024 there were 3 plans.")
        self.check()
        self.assertEqual(self.kinds(), ["uncited"])
        self.assertIn("4.500", self.result["flags"][0]["detail"])

    def test_unverifiable_source(self):
        self.report("Nothing [1].")
        self.check()
        self.assertEqual(self.kinds(), ["unverifiable"])

    def test_summary_line_replaced_and_check_md(self):
        self.page(URL1, "Fiyat 2,61 TL")
        self.report("Fiyat 2,61 TL [1].\n\n**Kaynak kontrolü:** pending")
        result = self.check()
        text = (self.run / "report.md").read_text(encoding="utf-8")
        self.assertIn("**Kaynak kontrolü:** script, page snapshots — 1 of 1 figures matched", text)
        self.assertNotIn("pending", text)
        self.assertIn(result["summary"], (self.run / "check.md").read_text(encoding="utf-8"))

    def test_evidence_md_gets_check_line_and_report_untouched(self):
        self.page(URL1, "Fiyat 2,61 TL")
        self.report("Fiyat 2,61 TL [1].\n\nSource check: pending")
        (self.run / "evidence.md").write_text("Source check: pending\n", encoding="utf-8")
        before = (self.run / "report.md").read_text(encoding="utf-8")
        result = self.check()
        self.assertEqual((self.run / "report.md").read_text(encoding="utf-8"), before)
        self.assertIn(f"Source check: {result['summary']}", (self.run / "evidence.md").read_text(encoding="utf-8"))

    def test_open_count_excludes_dispositioned_flags(self):
        self.page(URL1, "Fiyat 2,61 TL")
        self.report("Fiyat 2,61 TL [1]. Hane sayısı 4.500 oldu.")
        self.assertTrue(self.check()["summary"].endswith("1 flag, 1 open (check.md)"))
        path = self.run / "check.md"
        path.write_text(path.read_text(encoding="utf-8").replace("| disposition: |", "| fixed |"), encoding="utf-8")
        self.assertTrue(self.check()["summary"].endswith("1 flag, 0 open (check.md)"))

    def test_no_summary_line_added(self):
        self.page(URL1, "Fiyat 2,61 TL")
        self.report("Fiyat 2,61 TL [1].")
        before = (self.run / "report.md").read_text(encoding="utf-8")
        self.check()
        self.assertEqual((self.run / "report.md").read_text(encoding="utf-8"), before)

    def test_windows_bom_note(self):
        self.note(f'- Rate — “oran yüzde 2,5 oldu” {URL1} (opened 2026-10-28; primary)\r\n', encoding="utf-8-sig")
        self.note(f'- Other — "fee 7,25 TL" {URL2} (opened 2026-10-28; secondary)\r\n', "b.md", "utf-16")
        self.report("Oran %2,5 [1]; ücret 7,25 TL [2].", sources=((1, URL1), (2, URL2)))
        result = self.check()
        self.assertEqual(self.kinds(), [])
        self.assertEqual(result["matched"], 2)

    def test_written_out_numbers_match_both_ways(self):
        self.page(URL1, "Katılımcı bin 550 kişi. Toplam 4472 kayıt. Nüfus 12.345.678 kişi.")
        self.report("1550 kişi katıldı [1]. Kayıt 4 bin 472 [1]. Nüfus 12,3 milyon [1].")
        result = self.check()
        self.assertEqual(self.kinds(), [])
        self.assertEqual(result["matched"], 3)

    def test_cjk_source_and_dotted_dates_match(self):
        self.page(URL1, "储能占比57.7%，2026年4月21日发布。Resmî Gazete 15.07.2025 tarihli.")
        self.report("Pay %57,7 [1]. Yayın 21 Nisan 2026 [1]. Karar 15 Temmuz 2025 [1].")
        result = self.check()
        self.assertEqual(self.kinds(), [])
        self.assertEqual((result["matched"], result["figures"]), (5, 5))

    def test_dotted_date_is_split_on_the_source_side_only(self):
        self.page(URL1, "Tarih 15.07.2025.")
        self.report("Tarih 15.07.2025 [1]. Oran 15,07 [1].")
        self.check()
        self.assertEqual(self.kinds(), [])
        self.assertEqual([n.text for n in vc.numbers("15.07.2025")], ["15.07"])  # report side unchanged

    def test_uncited_table_row_is_low_severity(self):
        self.page(URL1, "Fiyat 2,61 TL")
        self.report("Fiyat 2,61 TL [1].\n\n| İl | Nüfus |\n|---|---|\n| Ankara | 5.800.000 |")
        self.check()
        self.assertEqual(self.kinds(), ["uncited-table"])
        self.assertIn("low severity", self.result["flags"][0]["detail"])

    def test_mid_line_check_label_and_date_lines(self):
        self.page(URL1, "Fiyat 2,61 TL")
        self.report("Tarih: 2026-10-29 · Source check: pending\n\nAs of: 29 October 2026\n\n"
                    "Güncel: 2026-10-01\n\nFiyat 2,61 TL [1].")
        self.check()
        self.assertEqual(self.kinds(), [])
        text = (self.run / "report.md").read_text(encoding="utf-8")
        self.assertIn("Tarih: 2026-10-29 · Source check: script, page snapshots", text)
        self.assertNotIn("pending", text)

    def test_dispositions_survive_rerun(self):
        self.page(URL1, "Fiyat 2,61 TL")
        self.report("Fiyat 2,61 TL [1]. Hane sayısı 4.500 | 7 oldu.")
        self.check()
        path = self.run / "check.md"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "| disposition: |", "| false alarm: from census | table |"), encoding="utf-8")
        self.check()
        self.assertIn("| false alarm: from census | table |", path.read_text(encoding="utf-8"))

    def test_missing_report_exits_2(self):
        self.assertEqual(vc.main(["check", str(self.run)]), 2)
        self.assertEqual(vc.main(["check", str(self.run / "nope")]), 2)


WIKI = "https://tr.wikipedia.org/wiki/Elektrik"


class LabelTests(RunCase):
    def test_receipt_labels_parsed(self):
        self.note(f'- A — "span one here" {URL1} (opened 2026-10-28; official)\n'
                  f'- B — "span two here" {URL2} (opened 2026-10-28; secondary)\n'
                  f'- C — "span three" {WIKI} (opened 2026-10-28; lead; unverified)\n'
                  f'- D — "span four" https://x.org/a (opened 2026-10-28; derived)\n'
                  f'- E — "span five" https://x.org/b (opened 2026-10-28)\n')
        spans, labels = vc.load_receipts(self.run)
        self.assertEqual(labels[vc.norm_url(URL1)], [("official", False)])
        self.assertEqual(labels[vc.norm_url(URL2)], [("press", False)])
        self.assertEqual(labels[vc.norm_url(WIKI)], [("lead", True)])
        self.assertEqual(labels["x.org/a"], [("derived", False)])
        self.assertEqual(labels["x.org/b"], [(None, False)])
        self.assertEqual(spans["x.org/b"], ["span five"])

    def test_lead_only_severity_by_section(self):
        self.page(URL1, "nothing numeric")
        self.report("## Summary\n\nElectricity is regulated [2].\n\n## Details\n\nIt is old [2]. "
                    "It is regulated [1; 2].", sources=((1, URL1), (2, WIKI)))
        self.check()
        lead = [f for f in self.result["flags"] if f["kind"] == "lead-only"]
        self.assertEqual(len(lead), 2)
        self.assertIn("high severity", lead[0]["detail"])
        self.assertIn("medium severity", lead[1]["detail"])

    def test_lead_by_receipt_label_and_domain_overridden(self):
        self.note(f'- A — "rate went up" {URL2} (opened 2026-10-28; lead)\n'
                  f'- B — "rate went up" {WIKI} (opened 2026-10-28; scholarly)\n')
        self.report("Rate went up [1]. Rate went up [2].", sources=((1, URL2), (2, WIKI)))
        self.check()
        lead = [f for f in self.result["flags"] if f["kind"] == "lead-only"]
        self.assertEqual([f["urls"] for f in lead], [[URL2]])

    def test_source_mix_and_evidence_md(self):
        self.note(f'- A — "x y z" {URL1} (opened 2026-10-28; primary)\n'
                  f'- A2 — "x y z" {URL1} (opened 2026-10-28; press)\n'
                  f'- B — "x y z" {URL2} (opened 2026-10-28; secondary)\n'
                  f'- B2 — "x y z" {URL2} (opened 2026-10-28; press unverified)\n')
        self.report("A [1]. B [2]. C [3]. D [4].",
                    sources=((1, URL1), (2, URL2), (3, WIKI), (4, "https://x.org/c"), (5, "https://x.org/d")))
        (self.run / "evidence.md").write_text("# Evidence\n\n**Kaynak kontrolü:** pending\n"
                                              "Kaynak dağılımı: pending\n", encoding="utf-8")
        result = self.check()
        mix = "1 primary, 0 official, 0 scholarly, 1 press, 1 lead, 1 unlabelled"
        self.assertEqual(result["mix"], mix)
        self.assertIn(f"Source mix: {mix}", (self.run / "check.md").read_text(encoding="utf-8"))
        evidence = (self.run / "evidence.md").read_text(encoding="utf-8")
        self.assertIn(f"**Kaynak kontrolü:** {result['summary']}", evidence)
        self.assertIn(f"Kaynak dağılımı: {mix}", evidence)
        self.assertNotIn("pending", evidence)


OLD = ('# R\n\n## Özet\n\nKayıt 4.472 oldu [1]. Kurul "tarifeyi değiştirdi ve yeni dönem başladı" dedi [2-3].\n\n'
       'Source check: x 1 of 2\n\n## Kaynaklar\n\n[1] A. https://a.org/1\n[2] B. https://b.org/2\n'
       '[3] C. https://c.org/3\n')


class DiffTests(unittest.TestCase):
    def test_rephrase_with_written_numbers_is_clean(self):
        new = OLD.replace("Kayıt 4.472 oldu [1].", "Toplam kayıt sayısı 4 bin 472 olarak gerçekleşti [1].")
        new = new.replace("[2-3]", "[2, 3]").replace("x 1 of 2", "y 5 of 9")
        self.assertEqual(vc.diff(OLD, new), [])

    def test_lost_and_changed_items(self):
        new = (OLD.replace("4.472", "4.500").replace(" [1].", ".").replace("yeni dönem", "yeni bir dönem")
               .replace("https://c.org/3", "https://c.org/9"))
        out = vc.diff(OLD, new)
        text = "\n".join(out)
        self.assertIn("number missing: 4.472 (was in: Kayıt 4.472 oldu [1].)", text)
        self.assertIn("number added: 4.500", text)
        self.assertIn("citation missing: [1]", text)
        self.assertIn("quote missing or altered: “tarifeyi değiştirdi ve yeni dönem başladı”", text)
        self.assertIn("source [3] changed: https://c.org/3 -> https://c.org/9", text)

    def test_cli_exit_codes(self):
        tmp = Path(tempfile.mkdtemp(prefix="vafer-diff-"))
        try:
            (tmp / "old.md").write_text(OLD, encoding="utf-8")
            (tmp / "same.md").write_text(OLD.replace("oldu", "olarak kaydedildi"), encoding="utf-8")
            (tmp / "bad.md").write_text(OLD.replace("[2-3]", "[2]"), encoding="utf-8")
            out = io.StringIO()
            stdout, sys.stdout = sys.stdout, out
            try:
                codes = [vc.main(["diff", str(tmp / "old.md"), str(tmp / n)]) for n in ("same.md", "bad.md", "no.md")]
            finally:
                sys.stdout = stdout
            self.assertEqual(codes, [0, 1, 2])
            self.assertIn("citation missing: [3]", out.getvalue())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_added_citations_and_sources_pass(self):
        new = OLD.replace("oldu [1].", "oldu [1; 4].") + "[4] D. https://d.org/4\n"
        out = vc.diff(OLD, new)
        self.assertEqual([c for c in out if "(ok)" not in c], [], out)
        self.assertIn("citation added (ok): [4]", "\n".join(out))
        self.assertIn("source [4] added (ok): https://d.org/4", out)

    def test_citation_detached(self):
        new = OLD.replace("Kayıt 4.472 oldu [1].", "Kayıt 4.472 oldu. Bu veri resmidir [1].")
        out = [c for c in vc.diff(OLD, new) if "(ok)" not in c]
        self.assertEqual(len(out), 1, out)
        self.assertTrue(out[0].startswith("citation detached: Kayıt 4.472 oldu [1]. -> now: Kayıt 4.472 oldu."), out)


class FakeResponse(io.BytesIO):
    def __init__(self, body, ctype):
        super().__init__(body)
        self.headers = email.message.Message()
        self.headers["Content-Type"] = ctype


class FetchTests(RunCase):
    def test_file_url_windows_1254_and_table_rows(self):
        html = ('<html><head><meta charset="windows-1254"><title>t</title><script>var a=1;</script></head>'
                '<body><nav>menu</nav><p>Elektrik tarifeleri güncellendi.</p>'
                '<table><tr><th>Abone</th><th>Fiyat</th></tr><tr><td>Mesken</td><td>2,61 TL/kWh</td></tr>'
                '</table><p>Şubat dönemi</p>' + PROSE + '</body></html>')
        src = self.run / "page.html"
        src.write_bytes(html.encode("cp1254"))
        url = src.as_uri()
        self.assertEqual(vc.cmd_fetch(self.run, [url]), 0)
        snaps = vc.load_snapshots(self.run)
        text = snaps[vc.norm_url(url)]
        self.assertIn("Elektrik tarifeleri güncellendi.", text)
        self.assertIn("Abone | Fiyat\nMesken | 2,61 TL/kWh", text)
        self.assertIn("Şubat dönemi", text)
        self.assertNotIn("menu", text)
        self.assertNotIn("var a", text)
        raw = next((self.run / "pages").glob("*.txt")).read_text(encoding="utf-8")
        self.assertTrue(raw.startswith(f"URL: {url}\nFetched: "))
        self.assertIn("Charset: windows-1254", raw)

    def test_retry_on_403_header_charset_and_bad_url(self):
        calls = []

        def fake_urlopen(req, timeout):
            calls.append(req.get_header("User-agent"))
            if req.full_url.endswith("/bad"):
                raise urllib.error.URLError("no route")
            if len(calls) == 1:
                raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", None, None)
            return FakeResponse(("<p>Çalışma ücreti 7,25 TL</p>" + PROSE).encode("iso-8859-9"),
                                "text/html; charset=iso-8859-9")

        original = vc.urlopen
        vc.urlopen = fake_urlopen
        out = io.StringIO()
        try:
            stdout, sys.stdout = sys.stdout, out
            vc.cmd_fetch(self.run, ["https://example.org/ok", "https://example.org/bad"])
        finally:
            sys.stdout = stdout
            vc.urlopen = original
        lines = out.getvalue().splitlines()
        self.assertTrue(lines[0].startswith("ok ") and lines[1].startswith("failed "), lines)
        self.assertNotEqual(calls[0], calls[1])
        self.assertIn("Çalışma ücreti 7,25 TL", vc.load_snapshots(self.run)["example.org/ok"])
        index = (self.run / "pages" / "index.tsv").read_text(encoding="utf-8")
        self.assertIn("https://example.org/bad\t\t", index)

    def test_empty_boilerplate_doc_binary_and_utf16(self):
        bodies = {"empty": (b"<p>Loading...</p>", "text/html"),
                  "nav": ("".join(f"<li>Menu item {i}</li>" for i in range(40)).encode(), "text/html"),
                  "doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, "application/octet-stream"),
                  "u16": (("Çalışma ücreti 7,25 TL\n" + PROSE).encode("utf-16"), "text/html; charset=iso-8859-9")}
        original = vc.urlopen
        vc.urlopen = lambda req, timeout: FakeResponse(*bodies[req.full_url.rsplit("/", 1)[1]])
        out = io.StringIO()
        try:
            stdout, sys.stdout = sys.stdout, out
            vc.cmd_fetch(self.run, [f"https://example.org/{k}" for k in bodies])
        finally:
            sys.stdout = stdout
            vc.urlopen = original
        lines = out.getvalue().splitlines()
        self.assertTrue(lines[0].startswith("failed empty (saved "), lines)
        self.assertTrue(lines[1].startswith("failed boilerplate (saved "), lines)
        self.assertEqual(lines[2], "failed doc-binary")
        self.assertTrue(lines[3].startswith("ok "), lines)
        self.assertEqual(len(list((self.run / "pages").glob("*.txt"))), 3)
        snaps = vc.load_snapshots(self.run)
        self.assertEqual(list(snaps), ["example.org/u16"])
        self.assertIn("Çalışma ücreti 7,25 TL", snaps["example.org/u16"])


ISKI, ASKI = "https://www.iski.istanbul/tarifeler", "https://www.aski.gov.tr/tarife"
SOURCE_LINE = "[1] Title — Publisher, year. URL"  # the format briefs.md gives researchers


class BriefedRunTests(RunCase):
    """A run folder laid out as SKILL.md and briefs.md describe; vafer_assemble must accept it."""

    def setUp(self):
        super().setUp()
        for url, text in ((ISKI, "2026 yılı konut tarifesi: 34,50 TL/m³."), (ASKI, "2026 tarifesi 41,20 TL/m³.")):
            self.page(url, text)
        self.note(f'- İSKİ 2026 — "2026 yılı konut tarifesi: 34,50 TL/m³" {ISKI} (opened 2026-12-04; official)\n')
        self.note(f'- ASKİ 2026 — "2026 tarifesi 41,20 TL/m³" {ASKI} (opened 2026-12-04; official)\n', "s2.md")
        self.part("sections/s1.md", "## İstanbul\n\nİSKİ'nin 2026 konut tarifesi metreküp başına 34,50 TL [1].",
                  (ISKI,))
        self.part("sections/s2.md", "## Ankara\n\nASKİ 2026'da metreküp başına 41,20 TL istiyor [1].", (ASKI,))
        self.part("front.md", "# Su tarifeleri\n\nAnkara'da su İstanbul'dan pahalı: 41,20 TL'ye karşı 34,50 TL "
                  "[1, 2].\n\n## Bir bakışta\n\n| Şehir | TL/m³ |\n|---|---|\n| İstanbul | 34,50 [2] |\n"
                  "| Ankara | 41,20 [1] |", (ASKI, ISKI))
        self.part("back.md", "## Ayrışan kaynaklar\n\nYok.\n\n## Bilinmeyenler\n\nİzmir tarifesi bulunamadı.", ())
        (self.run / "evidence.md").write_text("Claude Code | WebSearch | shell+python+network | subagents | files\n\n"
                                              "Source check: pending\nSource mix: pending\n", encoding="utf-8")

    def part(self, name, body, urls):
        sources = "".join(f"\n{SOURCE_LINE.replace('[1]', f'[{n}]').replace('URL', u)}" for n, u in enumerate(urls, 1))
        path = self.run / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(body + ("\n\n## Sources\n" + sources if urls else "") + "\n", encoding="utf-8")

    def cli(self, *args):
        import contextlib
        import vafer_assemble
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = vafer_assemble.main([str(a) for a in args])
        return code, out.getvalue()

    def test_briefs_and_skill_give_this_layout(self):
        refs = SKILL_DIR / "references"
        briefs, skill = (refs / "briefs.md").read_text(encoding="utf-8"), (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        for phrase in (SOURCE_LINE, '"## Sources"', 'starting with the line "## {title}"',
                       "scripts/vafer_assemble.py fetch {run} ", "scripts/vafer_assemble.py lint {run} {id}"):
            self.assertIn(phrase, briefs)
        self.assertNotIn("renumber", briefs + skill)
        for phrase in ("front.md", "back.md", "scripts/vafer_assemble.py build <run> --order ",
                       "scripts/vafer_assemble.py check <run>"):
            self.assertIn(phrase, skill)

    def test_lint_build_and_check_accept_the_run(self):
        self.assertEqual(self.cli("lint", self.run, "s1"), (0, "lint: clean\n"))
        code, out = self.cli("build", self.run, "--order", "s1,s2")
        self.assertEqual(code, 0, out)
        self.assertIn("no warnings", out.splitlines(), out)
        report = (self.run / "report.md").read_text(encoding="utf-8")
        self.assertEqual(report.count("## Sources"), 0)
        self.assertIn(f"## Kaynaklar\n\n[1] Title — Publisher, year. {ASKI}\n[2] Title — Publisher, year. {ISKI}\n",
                      report)
        self.assertIn("34,50 TL [2].", report)
        code, out = self.cli("check", self.run)
        self.assertEqual(code, 0, out)
        self.assertIn("no open flags", out.splitlines(), out)
        evidence = (self.run / "evidence.md").read_text(encoding="utf-8")
        self.assertIn("Source check: script, page snapshots — 8 of 8 figures matched", evidence)
        self.assertNotIn("pending", evidence)

    def test_edit_guard_on_a_section_file(self):
        before, after = self.run / "before-edit" / "s1.md", self.run / "sections" / "s1.md"
        before.parent.mkdir()
        shutil.copyfile(after, before)
        text = after.read_text(encoding="utf-8")
        cases = {"İSKİ 2026'da metreküp için 34,50 TL alıyor [1].": 0, "İSKİ 2026'da metreküp için 34,90 TL alıyor [1].": 1}
        for sentence, code in cases.items():
            after.write_text(text.replace("İSKİ'nin 2026 konut tarifesi metreküp başına 34,50 TL [1].", sentence),
                             encoding="utf-8")
            with self.subTest(sentence=sentence):
                self.assertEqual(vc.main(["diff", str(before), str(after)]), code)
        self.assertIn("no warnings", self.cli("build", self.run)[1].splitlines())  # before-edit/ is not read


if __name__ == "__main__":
    unittest.main()
