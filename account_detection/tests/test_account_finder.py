"""레퍼런스 구현 단위 테스트 (엑셀 없이 실행).

    python -m unittest discover -s account_detection/tests -v

기대값은 tools/excel_differential_test.py 로 엑셀에서 재계산해 확인한 결과다.
이식한 프로그램도 같은 시나리오로 같은 결과가 나와야 한다.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference"))
sys.path.insert(0, str(ROOT / "tests"))
from account_finder import find_accounts, line_matches, load_rules  # noqa: E402
from value_extractor import excel_value, extract_group_values  # noqa: E402
from scenarios import S1_ROWS, S2_ROWS, S3_ROWS, S4_ROWS, S5_ROWS, S6_ROWS  # noqa: E402

RULES = load_rules()                                                   # 2026 (최신)
RULES_V12 = load_rules(ROOT / "rules" / "account_rules_v12.json")      # 2020 v12


def run(rows, sid, rules=RULES):
    grid = [list(r) + [None] * (8 - len(r)) for r in rows]
    res = find_accounts([r[0] for r in grid], rules, sid)
    out = {}
    for group in rules["accounts"][sid]:
        order = [a["name"] for a in group["accounts"]]
        fb = {a["name"]: a["fallback_values_from"] for a in group["accounts"] if a["fallback_values_from"]}
        gv = extract_group_values(grid, {n: res.accounts[n].line for n in order}, order,
                                  sid, group["group"], fb)
        for n in order:
            out[n] = (res.accounts[n].line, gv.current[n], gv.prior[n])
        out["_first_period_" + group["group"]] = gv.first_period
    return res, out


class LineMatch(unittest.TestCase):
    def test_spacing_and_order_ignored(self):
        self.assertTrue(line_matches("자 산 총 계", "자산총계", ""))
        self.assertTrue(line_matches("계총산자", "자산총계", ""))          # 글자 순서 무관
        self.assertTrue(line_matches("Ⅳ. 자산총계(주석 5)", "자산총계", ""))

    def test_excluded_chars(self):
        self.assertFalse(line_matches("부채와자본총계", "부채총계", "본"))
        self.assertFalse(line_matches("매출원가", "매출", "상제서용기원가총"))
        self.assertFalse(line_matches("중단영업이익", "영업이익", "중기외"))
        self.assertFalse(line_matches("비지배지분순이익", "순이익", "법계중포비귀지"))

    def test_missing_char(self):
        self.assertFalse(line_matches("총부채", "부채총계", "본"))   # '계' 없음 → 못 찾음


class ExcelValue(unittest.TestCase):
    def test_conversions(self):
        self.assertEqual(excel_value("1,234"), 1234.0)
        self.assertEqual(excel_value("(7,000)"), -7000.0)
        self.assertEqual(excel_value("1 234\xa0567"), 1234567.0)
        self.assertEqual(excel_value("21,32"), "21,32")    # 주석번호는 문자 그대로
        self.assertEqual(excel_value("-"), "-")
        self.assertEqual(excel_value(None), 0.0)


class Scenarios(unittest.TestCase):
    def test_s1_variants_and_fallbacks(self):
        res, out = run(S1_ROWS, "연결")
        self.assertEqual(out["자산총계"], (7, 3000000, 2500000))          # '자 산 합 계'
        self.assertEqual(out["부채총계"], (10, 1000000, 800000))          # '부 채 합 계'
        self.assertEqual(out["자본총계"], (16, 2000000, 1700000))         # '부채및자본총계'(17행) 제외
        self.assertEqual(out["자본금"], (13, 1200000, 1200000))           # 납입자본으로 대체
        self.assertEqual(res.accounts["자본금"].via_fallback, "납입자본")
        self.assertEqual(out["영업이익"], (24, 200000, 100000))           # '영업손실'
        self.assertEqual(out["당기순이익"], (29, 300000, 150000))         # '당기순손실'
        self.assertEqual(out["지배기업 소유주지분 순이익"], (30, 280000, 140000))

    def test_s2_section_end_and_window_quirk(self):
        res, out = run(S2_ROWS, "개별")
        self.assertEqual(out["자산총계"][0], 3)            # 두 번째 '재무상태표'(7행) 이후는 무시
        self.assertEqual(out["영업이익"], (12, 8000, -7000))
        # EXCEL-QUIRK: 영업이익 앞(10행)에 '기타비용'이 있으면 영업이익 줄(12행)이 잡힌다
        self.assertEqual(out["기타영업외비용"][0], 12)

    def test_s3_three_years_and_first_period(self):
        res, out = run(S3_ROWS, "개별")
        self.assertEqual(out["자산총계"], (4, 50000, 40000))   # 금액열 6개 → 당기 1+2, 전기 3+4
        self.assertTrue(out["_first_period_손익계산서"])       # 금액열 2개, 영업이익 한쪽만 0
        self.assertEqual(out["영업이익"], (11, 0, -3000))      # 검증시트는 이 경우 전기값을 당기로 씀


class Version2026Changes(unittest.TestCase):
    """v12 → 2026 에서 바뀐 동작. 기대값은 두 버전 엑셀로 각각 재계산해 확인했다."""

    def test_capital_surplus_excluded(self):
        self.assertEqual(run(S4_ROWS, "연결", RULES_V12)[1]["자본금"][0], 3)   # v12: 자본잉여금
        self.assertEqual(run(S4_ROWS, "연결")[1]["자본금"][0], 4)              # 2026: 자본금

    def test_paid_in_capital_fallback_now_works(self):
        self.assertEqual(run(S5_ROWS, "연결", RULES_V12)[1]["자본금"][0], 4)   # v12: 자본잉여금
        res, out = run(S5_ROWS, "연결")
        self.assertEqual(out["자본금"][0], 3)
        self.assertEqual(res.accounts["자본금"].via_fallback, "납입자본")

    def test_eps_excluded_from_net_income(self):
        self.assertEqual(run(S4_ROWS, "연결", RULES_V12)[1]["당기순이익"][0], 13)  # v12: 기본주당순이익
        self.assertEqual(run(S4_ROWS, "연결")[1]["당기순이익"][0], 14)

    def test_controlling_interest_range(self):
        self.assertEqual(run(S4_ROWS, "연결", RULES_V12)[1]["지배기업 소유주지분 순이익"][0], 11)
        self.assertEqual(run(S4_ROWS, "연결")[1]["지배기업 소유주지분 순이익"], (16, 65000, 55000))

    def test_quirk_range_unbounded_without_net_income_label(self):
        # EXCEL-QUIRK(2026): '순이익' 줄이 없으면(순손실만) 범위 시작이 1행으로 풀린다
        self.assertEqual(run(S5_ROWS, "연결")[1]["지배기업 소유주지분 순이익"][0], 11)

    def test_total_assets_wording_still_unsupported(self):
        for rules in (RULES, RULES_V12):
            out = run(S6_ROWS, "연결", rules)[1]
            for k in ("자산총계", "부채총계", "자본총계"):
                self.assertIsNone(out[k][0])
            self.assertEqual(out["비지배지분"], (None, 0, 0))   # 못 찾아도 0 (오류검증 E14 IFERROR)


if __name__ == "__main__":
    unittest.main()


class KnownLimitsFound2612(unittest.TestCase):
    """docs/04 §3 L21~L26: 웹앱 26.12 개선판 전수 검증 중 발견해 레퍼런스(=엑셀)로 재현한 한계.
    엑셀 동작을 그대로 기록한 테스트다. 엑셀 규칙을 고치면 이 기대값도 함께 바꾼다."""
    BS = ["연결재무상태표", "제 5 기 2024년 12월 31일 현재", "과 목", "자산", "자산총계", "부채", "부채총계", "자본"]
    IS = ["연결포괄손익계산서", "제 5 기 2024년 1월 1일부터 2024년 12월 31일까지", "매출액", "영업이익",
          "법인세비용차감전순이익", "법인세비용"]

    def line(self, lines, acc):
        a = find_accounts(lines, RULES, "연결").accounts[acc]
        return (a.line, lines[a.line - 1] if a.line else None)

    def test_l21_paid_in_capital_with_share_premium(self):
        lines = self.BS + ["Ⅰ. 납입자본", "Ⅱ. 기타자본구성요소", "Ⅲ. 이익잉여금", "자본총계"] + self.IS + ["당기순이익"]
        self.assertEqual(self.line(lines, "자본금"), (9, "Ⅰ. 납입자본"))

    def test_l22_common_paid_in_row_ignored(self):
        lines = self.BS + ["Ⅰ. 납입자본", "보통주납입자본", "보통주주식발행초과금", "자본총계"] + self.IS + ["당기순이익"]
        self.assertEqual(self.line(lines, "자본금"), (9, "Ⅰ. 납입자본"))

    def test_l23_continuing_part_taken_as_parent_net(self):
        lines = self.BS + ["자본금", "자본총계"] + self.IS + [
            "계속영업 당기순이익", "중단영업 당기순이익(손실)", "Ⅹ. 당기순이익", "XI. 계속영업 당기순이익의 귀속",
            "지배기업소유주지분", "비지배지분", "XII. 중단영업 당기순이익(손실)의 귀속", "지배기업소유주지분", "비지배지분"]
        self.assertEqual(self.line(lines, "지배기업 소유주지분 순이익")[0], 21)   # 계속영업 귀속의 지배 몫(일부)

    def test_l24_first_part_before_overall_attribution(self):
        lines = self.BS + ["자본금", "자본총계"] + self.IS + [
            "Ⅹ. 연결당기순이익(손실)", "XI. 기타포괄손익", "XII. 연결총포괄이익(손실)", "XIII. 연결당기순이익(손실)의 귀속",
            "계속영업당기순이익(손실)의 귀속", "지배기업의 소유지분", "비지배지분", "중단영업당기순이익(손실)의 귀속",
            "지배기업의 소유지분", "비지배지분", "당기순이익(손실)의 귀속", "지배기업의 소유지분", "비지배지분"]
        self.assertEqual(self.line(lines, "지배기업 소유주지분 순이익")[0], 22)   # 전체 귀속(28행)이 아니라 계속영업 몫

    def test_l25_only_comprehensive_attribution(self):
        lines = self.BS + ["자본금", "자본총계"] + self.IS + [
            "당기순이익", "기타포괄손익", "당기총포괄이익", "당기총포괄이익의 귀속", "지배기업소유주지분", "비지배주주지분"]
        self.assertEqual(self.line(lines, "지배기업 소유주지분 순이익"), (None, None))

    def test_l26_no_attribution_with_nci_on_balance_sheet(self):
        lines = self.BS + ["지배기업의 소유지분", "자본금", "비지배지분", "자본총계"] + self.IS + [
            "당기순이익(손실)", "기타포괄손익(법인세차감후)", "당기총포괄손실"]
        self.assertEqual(self.line(lines, "지배기업 소유주지분 순이익"), (None, None))
