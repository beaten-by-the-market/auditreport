-- 감사보고서 제출 공시(거래소 수시공시) 수집 DB
-- 실행: python scripts/s00_init_db.py  (이 파일을 그대로 실행한다. 여러 번 돌려도 안전)
--
-- 흐름  au_list_window ─ s01 ─▶ au_filing ─ s02 ─▶ au_main ─ s03 ─▶ au_body ─ s04 ─▶ au_body_field
--                                              └──────── s05 ─▶ au_attach ─▶ au_attach_doc
-- au_field_dict · au_form 은 s04 가 au_body_field 에서 매번 다시 만든다(파생 테이블).

CREATE DATABASE IF NOT EXISTS dart_audit DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE dart_audit;

-- ── s01 목록 ──────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS au_list_window (
    bgn_de        CHAR(8)      NOT NULL,
    end_de        CHAR(8)      NOT NULL,
    total_count   INT          COMMENT 'OpenDART 가 알려 준 거래소공시(I) 최종본 전체 건수',
    n_rows        INT          COMMENT '실제로 받은 행 수',
    n_audit       INT          COMMENT '그중 감사보고서제출 행 수',
    n_pages       INT,
    status        ENUM('done','partial','error') NOT NULL,
    collected_at  DATETIME     NOT NULL,
    PRIMARY KEY (bgn_de, end_de)
) ENGINE=InnoDB COMMENT='s01 조회 창(3개월) 수집 기록 — 창이 끝난 뒤 받은 창은 다시 받지 않는다';

CREATE TABLE IF NOT EXISTS au_filing (
    rcept_no          VARCHAR(14)  NOT NULL COMMENT '접수번호',
    corp_code         CHAR(8)      NOT NULL,
    corp_name         VARCHAR(200),
    stock_code        VARCHAR(6),
    corp_cls          CHAR(1)      COMMENT 'OpenDART corp_cls (조회 시점 기준: Y 유가 · K 코스닥 · N 코넥스 · E 기타)',
    rm                VARCHAR(20)  COMMENT 'OpenDART 비고 (코=코스닥 소관, 유=유가증권 소관 …, 제출 당시 기준)',
    report_nm         VARCHAR(300) NOT NULL COMMENT '보고서명 (연속 공백을 한 칸으로)',
    rev_kind          ENUM('original','content','attach','add','other') NOT NULL
                      COMMENT '[기재정정]=content · [첨부정정]=attach · [첨부추가]=add · 그 밖의 대괄호=other',
    subject           ENUM('self','subsidiary') NOT NULL COMMENT '(자회사의 주요경영사항) 이면 subsidiary',
    name_note         VARCHAR(200) COMMENT '보고서명 뒤 괄호 설명 (2024사업연도 · 자회사의 주요경영사항 …)',
    rcept_dt          CHAR(8)      NOT NULL,
    flr_nm            VARCHAR(200),
    rcept_no_new      VARCHAR(14)  COMMENT '본문이 담긴 공시. [첨부정정]만 다른 번호(DART 화면 family 첫 옵션), 나머지는 자기 자신',
    rcept_no_new_src  ENUM('self','family_first','family_first_after_amend','fallback_no_family','fallback_not_fetched')
                      COMMENT 'rcept_no_new 를 정한 경로 (kospi-charter R3 와 같은 값)',
    is_final          TINYINT(1)   NOT NULL DEFAULT 1 COMMENT '마지막 목록 조회에도 최종본으로 나왔는가. 0 = 그 뒤 정정되어 목록에서 빠짐',
    list_bgn_de       CHAR(8)      COMMENT '이 행을 받은 조회 창',
    first_seen_at     DATETIME     NOT NULL,
    last_seen_at      DATETIME     NOT NULL,
    PRIMARY KEY (rcept_no),
    KEY ix_au_corp (corp_code, rcept_dt),
    KEY ix_au_stock (stock_code),
    KEY ix_au_cls (corp_cls, is_final),
    KEY ix_au_new (rcept_no_new)
) ENGINE=InnoDB COMMENT='감사보고서제출 공시 목록 (OpenDART list.json pblntf_ty=I, last_reprt_at=Y)';

-- ── s02 DART 공시 화면 (main.do) ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS au_main (
    rcept_no      VARCHAR(14)  NOT NULL COMMENT '연 화면의 접수번호 (au_filing.rcept_no 또는 rcept_no_new)',
    status        ENUM('ok','no_viewdoc','error') NOT NULL,
    url           VARCHAR(300) NOT NULL,
    view_rcp_no   VARCHAR(14)  COMMENT '화면 첫 viewDoc 의 rcpNo (본문 문서)',
    view_dcm_no   VARCHAR(14)  COMMENT '화면 첫 viewDoc 의 dcmNo',
    family_json   JSON         COMMENT '<select id=family> 본문 버전들 [{rcpNo,title}] — 최신이 앞',
    att_json      JSON         COMMENT '<select id=att> 첨부문서 [{title,date,tags,name,rcpNo,dcmNo,url,order}] — 공시 가족 전체',
    page_gz       MEDIUMBLOB   COMMENT 'main.do HTML (UTF-8 gzip)',
    error         VARCHAR(500),
    fetched_at    DATETIME     NOT NULL,
    PRIMARY KEY (rcept_no)
) ENGINE=InnoDB COMMENT='DART 공시 화면 — family(본문 목록) · att(첨부 목록) 원천';

-- ── s03 공시 본문 ─────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS au_body (
    rcept_no      VARCHAR(14)  NOT NULL COMMENT '본문 공시 접수번호 (= au_filing.rcept_no_new)',
    status        ENUM('ok','empty','error') NOT NULL,
    dcm_no        VARCHAR(14),
    main_url      VARCHAR(300),
    viewer_url    VARCHAR(400) COMMENT 'viewer.do 주소 (노드가 여럿이면 첫 노드)',
    viewer_urls   JSON         COMMENT '받은 viewer.do 주소 전부',
    html_gz       MEDIUMBLOB   COMMENT '본문 HTML (UTF-8 gzip). 노드가 여럿이면 <!-- node k --> 로 이어 붙임',
    html_bytes    INT,
    n_tables      SMALLINT,
    form_sig      CHAR(10)     COMMENT 's04 가 붙이는 서식 서명 (au_form.form_sig)',
    parse_ver     SMALLINT     COMMENT 's04 파서 버전. 낮으면 다시 파싱',
    error         VARCHAR(500),
    fetched_at    DATETIME     NOT NULL,
    parsed_at     DATETIME,
    PRIMARY KEY (rcept_no),
    KEY ix_ab_form (form_sig)
) ENGINE=InnoDB COMMENT='감사보고서제출 공시 본문 HTML (코스닥)';

-- ── s04 본문 표 → 필드 (세로형) ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS au_body_field (
    rcept_no      VARCHAR(14)  NOT NULL COMMENT 'au_body.rcept_no',
    tbl_seq       SMALLINT     NOT NULL COMMENT '본문 안 표 순번 (0부터)',
    row_seq       SMALLINT     NOT NULL COMMENT '표 안 행 순번 (0부터, 칸 펼친 뒤)',
    val_seq       SMALLINT     NOT NULL COMMENT '행 안 값 순번 (0부터)',
    tbl_kind      VARCHAR(20)  NOT NULL COMMENT 'con 연결요약 · main 감사의견 및 재무내용(별도) · cap_impair 자본잠식 · pretax_loss 법차손 · op_loss 영업손실 · impair_ratio 손상차손 · correction 정정사항 · corr_date 정정일자 · unknown',
    field_key     VARCHAR(250) NOT NULL COMMENT 'tbl_kind.항목(번호·기호·공백 제거). 같은 표에 같은 항목이 또 나오면 #2 …',
    period        VARCHAR(8)   NOT NULL COMMENT 'T · T-1 … T-4 · before/after(정정전·후) · 빈 값(기간 없는 값)',
    section       VARCHAR(300) COMMENT '바로 위 소제목 행 원문',
    item_raw      VARCHAR(600) COMMENT '항목 원문 (여러 칸이면 | 로 이음)',
    col_raw       VARCHAR(200) COMMENT '열 제목 원문',
    value_text    TEXT,
    value_num     DECIMAL(30,4) COMMENT '숫자로 읽히면 (괄호·△ 는 음수)',
    PRIMARY KEY (rcept_no, tbl_seq, row_seq, val_seq),
    KEY ix_abf_key (field_key, period)
) ENGINE=InnoDB COMMENT='본문 표를 항목·기간별 값으로 편 것 — 서식이 바뀌어도 스키마를 바꾸지 않는 세로형';

CREATE TABLE IF NOT EXISTS au_field_dict (
    field_key     VARCHAR(250) NOT NULL,
    tbl_kind      VARCHAR(20)  NOT NULL,
    item_example  VARCHAR(600),
    periods       VARCHAR(100) COMMENT '나온 기간 값들',
    n_bodies      INT,
    first_dt      CHAR(8)      COMMENT '이 항목이 나온 가장 이른 접수일',
    last_dt       CHAR(8),
    PRIMARY KEY (field_key)
) ENGINE=InnoDB COMMENT='[파생] 항목 사전 — 언제부터 언제까지 쓰인 항목인지 (서식 개정 추적)';

CREATE TABLE IF NOT EXISTS au_form (
    form_sig      CHAR(10)     NOT NULL,
    tbl_kinds     VARCHAR(300) COMMENT '표 종류 순서 (정정 표 제외)',
    n_fields      INT,
    field_keys    JSON,
    n_bodies      INT,
    first_dt      CHAR(8),
    last_dt       CHAR(8),
    example_rcept_no VARCHAR(14),
    PRIMARY KEY (form_sig)
) ENGINE=InnoDB COMMENT='[파생] 서식 변형 — 표 종류·항목 집합이 같은 본문끼리 묶음';

-- ── s05 첨부 감사보고서 ───────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS au_attach (
    rcept_no      VARCHAR(14)  NOT NULL COMMENT 'au_filing.rcept_no',
    att_kind      ENUM('sep','con','etc') NOT NULL COMMENT 'sep=감사보고서 · con=연결감사보고서 · etc=기타공시첨부서류(감사보고서 첨부가 없는 공시만, s06)',
    status        ENUM('ok','absent','error') NOT NULL COMMENT 'absent = 첨부 목록에 그 이름이 없음',
    att_title     VARCHAR(300) COMMENT '첨부 목록 제목 원문 (YYYY.MM.DD [정정] 감사보고서)',
    att_date      CHAR(8),
    att_tags      VARCHAR(100),
    att_rcp_no    VARCHAR(14),
    att_dcm_no    VARCHAR(14),
    url           VARCHAR(300) COMMENT '첨부 화면 https://dart.fss.or.kr/dsaf001/main.do?rcpNo=…&dcmNo=…',
    n_cands       SMALLINT     COMMENT '같은 이름 첨부 후보 수 (가장 최신 1건을 고름)',
    error         VARCHAR(500),
    picked_at     DATETIME     NOT NULL,
    PRIMARY KEY (rcept_no, att_kind),
    KEY ix_aa_doc (att_rcp_no, att_dcm_no)
) ENGINE=InnoDB COMMENT='공시별 최신 감사보고서·연결감사보고서 선택 결과';

CREATE TABLE IF NOT EXISTS au_attach_doc (
    att_rcp_no    VARCHAR(14)  NOT NULL,
    att_dcm_no    VARCHAR(14)  NOT NULL,
    status        ENUM('ok','empty','error') NOT NULL,
    url           VARCHAR(300) NOT NULL,
    viewer_urls   JSON,
    n_nodes       SMALLINT,
    html_gz       LONGBLOB     COMMENT '첨부 원문 HTML (UTF-8 gzip). 노드가 여럿이면 <!-- node k --> 로 이어 붙임',
    html_bytes    INT,
    error         VARCHAR(500),
    fetched_at    DATETIME     NOT NULL,
    PRIMARY KEY (att_rcp_no, att_dcm_no)
) ENGINE=InnoDB COMMENT='첨부 감사보고서 원문 — 문서(rcpNo·dcmNo)마다 한 번만 받는다';

-- ── s06 기타공시첨부서류 안의 파일 (외국 법인 등: 감사보고서를 PDF 로 붙임) ───────────────
CREATE TABLE IF NOT EXISTS au_attach_file (
    att_rcp_no    VARCHAR(14)  NOT NULL,
    att_dcm_no    VARCHAR(14)  NOT NULL,
    file_seq      SMALLINT     NOT NULL COMMENT '원문 안 링크 순서 (0부터)',
    file_name     VARCHAR(300) COMMENT 'download.do 의 flNm (URL 디코드)',
    file_kind     ENUM('sep','con','other','unknown') NOT NULL COMMENT '파일 이름으로: 내부회계 → other, 연결/consolidated → con, 별도·개별/separate/standalone → sep',
    status        ENUM('ok','not_pdf','error') NOT NULL,
    url           VARCHAR(600) NOT NULL,
    file_bytes    INT,
    sha256        CHAR(64),
    body          LONGBLOB     COMMENT '파일 그대로 (PDF 는 이미 압축돼 있어 gzip 하지 않음)',
    error         VARCHAR(500),
    fetched_at    DATETIME     NOT NULL,
    PRIMARY KEY (att_rcp_no, att_dcm_no, file_seq)
) ENGINE=InnoDB COMMENT='첨부 원문이 링크로 거는 파일 (주로 PDF 감사보고서)';

-- 이미 만든 DB 에 etc 값 넣기 (같은 정의로 다시 실행해도 안전)
ALTER TABLE au_attach MODIFY att_kind ENUM('sep','con','etc') NOT NULL COMMENT 'sep=감사보고서 · con=연결감사보고서 · etc=기타공시첨부서류(감사보고서 첨부가 없는 공시만, s06)';
ALTER TABLE au_attach_file MODIFY file_kind ENUM('sep','con','other','unknown') NOT NULL COMMENT '파일 이름으로: 내부회계 → other, 연결/consolidated → con, 별도·개별/separate/standalone → sep';

-- ── s07 DeepSearch 재무 (거래소 서식 계정만, 연결·별도) ──────────────────────────────
-- 원천: DeepSearch GetFinancialStatements (NICE평가정보 재무데이터). 값은 원 단위.
CREATE TABLE IF NOT EXISTS ds_fin_batch (
    batch_id      INT          NOT NULL AUTO_INCREMENT,
    fs_scope      ENUM('con','sep') NOT NULL COMMENT 'con=consolidated=True · sep=consolidated=False',
    report_type   VARCHAR(8)   NOT NULL COMMENT 'IFRS (기본) · GAAP (IFRS 가 빈 회사만 다시)',
    n_codes       SMALLINT     NOT NULL,
    codes         JSON         NOT NULL COMMENT '종목코드 목록 (KRX: 접두어 없이)',
    query         VARCHAR(2000) NOT NULL COMMENT '보낸 compute 쿼리 (키는 들어 있지 않음)',
    status        ENUM('running','ok','error') NOT NULL,
    n_rows        INT          COMMENT '응답 행 수 (모든 계정)',
    n_hit_codes   SMALLINT     COMMENT '응답에 한 행이라도 있는 회사 수',
    n_values      INT          COMMENT 'ds_fin_value 에 넣은 행 수',
    raw_path      VARCHAR(200) COMMENT 'logs/deepsearch/ 아래 원본 응답 (json.gz)',
    sec           DECIMAL(8,1),
    error         VARCHAR(1000),
    started_at    DATETIME     NOT NULL,
    PRIMARY KEY (batch_id),
    KEY ix_dfb (fs_scope, report_type, status)
) ENGINE=InnoDB COMMENT='s07 DeepSearch 호출 기록 — 50개사 한 묶음이 한 번의 호출';

CREATE TABLE IF NOT EXISTS ds_fin_company (
    stock_code    VARCHAR(6)   NOT NULL,
    fs_scope      ENUM('con','sep') NOT NULL,
    status        ENUM('ok','empty') NOT NULL COMMENT 'empty = IFRS·GAAP 어느 쪽도 한 행도 없음 (연결 없는 회사, DeepSearch 미수록 등)',
    report_type   VARCHAR(8)   COMMENT '값을 받은 회계기준 (IFRS/GAAP), empty 면 NULL',
    gaap_tried    TINYINT(1)   NOT NULL DEFAULT 0 COMMENT 'IFRS 가 비어 GAAP 로 다시 불렀는가',
    entity_name   VARCHAR(100),
    n_periods     SMALLINT     COMMENT '받은 결산기 수',
    first_period  DATE,
    last_period   DATE,
    batch_id      INT          COMMENT '마지막으로 이 회사를 부른 묶음',
    updated_at    DATETIME     NOT NULL,
    PRIMARY KEY (stock_code, fs_scope)
) ENGINE=InnoDB COMMENT='s07 회사×기준별 결과 — 여기 있는 회사는 재실행 때 건너뛴다';

CREATE TABLE IF NOT EXISTS ds_fin_period (
    stock_code    VARCHAR(6)   NOT NULL,
    fs_scope      ENUM('con','sep') NOT NULL,
    period_end    DATE         NOT NULL COMMENT '결산기 말일 (DeepSearch date)',
    report_type   VARCHAR(8)   NOT NULL,
    type_id       VARCHAR(4)   COMMENT 'DeepSearch type_id (관측값 K)',
    bs_report_id  VARCHAR(4)   COMMENT '재무상태표 report_id (제조 11, 은행 A1, 증권 B1, 생보 C1, 손보 D1, 금융지주 F1 …)',
    is_report_id  VARCHAR(4)   COMMENT '손익계산서 report_id (12, A2, B2 …)',
    n_rows        SMALLINT     COMMENT '이 결산기 응답 행 수 (모든 계정)',
    n_keys        TINYINT      COMMENT '찾은 계정 수 (11개 중)',
    entity_name   VARCHAR(100),
    batch_id      INT,
    fetched_at    DATETIME     NOT NULL,
    PRIMARY KEY (stock_code, fs_scope, period_end)
) ENGINE=InnoDB COMMENT='s07 회사×기준×결산기 — 재무제표가 있었는지 (계정 행이 없으면 0/해당없음일 수 있음)';

CREATE TABLE IF NOT EXISTS ds_fin_value (
    stock_code    VARCHAR(6)   NOT NULL,
    fs_scope      ENUM('con','sep') NOT NULL,
    period_end    DATE         NOT NULL,
    account_key   VARCHAR(20)  NOT NULL COMMENT 'assets·liabilities·equity·equity_parent·nci·capital·revenue·op_income·pretax·net_income·net_income_parent',
    report_id     VARCHAR(4)   NOT NULL,
    account_id    VARCHAR(8)   NOT NULL,
    name_ko       VARCHAR(100) NOT NULL COMMENT '정확히 맞춘 DeepSearch 계정명',
    value         DECIMAL(22,2) COMMENT '원 단위 (DeepSearch 는 천원 또는 백만원에서 반올림된 값)',
    report_type   VARCHAR(8)   NOT NULL,
    entity_name   VARCHAR(100),
    batch_id      INT,
    fetched_at    DATETIME     NOT NULL,
    PRIMARY KEY (stock_code, fs_scope, period_end, account_key),
    KEY ix_dfv_key (account_key, fs_scope, period_end)
) ENGINE=InnoDB COMMENT='s07 DeepSearch 재무값 — 거래소 감사보고서제출 서식 11개 계정';

-- ── s08 정답 위치 라벨 (본문 값이 첨부 감사보고서의 어느 표·행·열에 있는지) ─────────────
CREATE TABLE IF NOT EXISTS lb_filing (
    rcept_no      VARCHAR(14)  NOT NULL COMMENT 'au_filing.rcept_no',
    rcept_no_new  VARCHAR(14),
    corp_cls      CHAR(1),
    corp_code     CHAR(8),
    stock_code    VARCHAR(6),
    corp_name     VARCHAR(200),
    sep_rcp_no    VARCHAR(14)  COMMENT '읽은 감사보고서(별도) 문서',
    sep_dcm_no    VARCHAR(14),
    con_rcp_no    VARCHAR(14)  COMMENT '읽은 연결감사보고서 문서',
    con_dcm_no    VARCHAR(14),
    n_labels      SMALLINT,
    n_found       SMALLINT     COMMENT 'unique·struct·multi_same·multi_diff 수',
    status_json   JSON         COMMENT 'lb_label.status 별 수',
    sec           DECIMAL(8,2),
    label_ver     SMALLINT     NOT NULL COMMENT 's08 LABEL_VER. 낮으면 다시 만든다',
    labeled_at    DATETIME     NOT NULL,
    PRIMARY KEY (rcept_no),
    KEY ix_lbf_corp (corp_code)
) ENGINE=InnoDB COMMENT='s08 공시별 처리 기록';

CREATE TABLE IF NOT EXISTS lb_label (
    rcept_no      VARCHAR(14)  NOT NULL,
    field_key     VARCHAR(120) NOT NULL COMMENT 'au_body_field.field_key (금액 계정만)',
    period        VARCHAR(4)   NOT NULL COMMENT 'T 당해 · T-1 직전',
    corp_cls      CHAR(1),
    basis         VARCHAR(4)   COMMENT '찾을 문서 sep·con (cap_impair·pretax_loss 는 연결 첨부가 있으면 con)',
    stmt_expect   VARCHAR(4)   COMMENT 'BS · IS',
    form_text     VARCHAR(100) COMMENT '본문 원문',
    form_value    DECIMAL(24,4) COMMENT '본문 값 (원)',
    status        VARCHAR(16)  NOT NULL COMMENT 'unique · struct · multi_same · multi_diff · nf_unit · nf_sign · nf_typo · nf_form_diff · nf_restate · nf_other · no_doc · fx · parse_fail · zero · no_value',
    reason        VARCHAR(300),
    n_cand        INT          COMMENT '값이 맞은 칸 수 (모든 표)',
    n_cand_rows   INT          COMMENT '값이 맞은 행 수',
    n_top_rows    INT          COMMENT '최고점 행 수',
    pick_rule     VARCHAR(30)  COMMENT 'single · first(multi) · struct_* (구조 규칙) · no_attr_ni_row',
    attr_none     TINYINT      COMMENT '지배주주 순이익: 손익 표에 지배 귀속 행이 없음 · 비지배 제외 자본: 재무상태표에 비지배 행이 없음',
    same_as       VARCHAR(200) COMMENT '본문에서 값이 같은 짝 필드 (예: con.당기순이익)',
    ds_value      DECIMAL(24,2) COMMENT 'DeepSearch 값 (같은 기준·기간, 손실 필드는 부호 바꿈)',
    ds_match      TINYINT      COMMENT '본문 값과 DeepSearch 값이 같은가 (100만원 또는 0.05%)',
    pick_doc      VARCHAR(4)   COMMENT '고른 위치: sep·con 문서',
    pick_rcp_no   VARCHAR(14),
    pick_dcm_no   VARCHAR(14),
    pick_tbl      SMALLINT     COMMENT '문서 안 표 순번 (0부터, 중첩 표 제외)',
    pick_stmt     VARCHAR(4)   COMMENT 'BS IS CI CE CF RE NOTE PRE EXT',
    pick_row      SMALLINT     COMMENT '표 안 행 순번 (0부터, tr 순서)',
    pick_col      SMALLINT     COMMENT '펼친 격자 열',
    pick_col_period VARCHAR(4),
    pick_label_raw  VARCHAR(300),
    pick_label_norm VARCHAR(200),
    pick_ctx      VARCHAR(16)  COMMENT '손익 표 문맥: attr_ni attr_ci attr_head total_ni total_ci after_ni after_ci none',
    pick_head     VARCHAR(100) COMMENT '귀속 머리줄 원문',
    pick_cell_text VARCHAR(60),
    pick_unit     INT          COMMENT '표 단위 배율',
    pair_ok       TINYINT      COMMENT '같은 행 다른 기간 값도 본문과 맞음',
    sign_ok       TINYINT,
    pick_score    DECIMAL(6,2),
    label_ver     SMALLINT     NOT NULL,
    PRIMARY KEY (rcept_no, field_key, period),
    KEY ix_lbl_status (field_key, status),
    KEY ix_lbl_doc (pick_rcp_no, pick_dcm_no, pick_tbl, pick_row)
) ENGINE=InnoDB COMMENT='s08 정답 위치 라벨 — 공시 x 필드 x 기간';

CREATE TABLE IF NOT EXISTS lb_cand (
    rcept_no      VARCHAR(14)  NOT NULL,
    field_key     VARCHAR(120) NOT NULL,
    period        VARCHAR(4)   NOT NULL,
    cand_seq      SMALLINT     NOT NULL COMMENT '점수 순 (0부터), 30개까지',
    doc_kind      VARCHAR(4),
    att_rcp_no    VARCHAR(14),
    att_dcm_no    VARCHAR(14),
    tbl_seq       SMALLINT,
    stmt_kind     VARCHAR(4),
    part_no       SMALLINT     COMMENT '같은 재무제표의 몇 번째 숫자 표 (쪽 넘김)',
    row_seq       SMALLINT,
    col_seq       SMALLINT,
    col_period    VARCHAR(4),
    label_raw     VARCHAR(300),
    label_norm    VARCHAR(200),
    prefix        VARCHAR(40)  COMMENT '번호 종류 roman num paren_num circle kor paren_kor dash',
    indent        SMALLINT     COMMENT '행 이름 앞 공백 수',
    head_attr     VARCHAR(100) COMMENT '귀속 머리줄 원문',
    ctx           VARCHAR(16),
    same_ord      SMALLINT     COMMENT '표 안 같은 정규화 이름 중 몇 번째',
    same_n        SMALLINT     COMMENT '표 안 같은 정규화 이름 수',
    cell_text     VARCHAR(60),
    unit_scale    INT,
    scale_used    VARCHAR(12)  COMMENT '맞춘 배율 (본문 / 칸)',
    unit_flag     VARCHAR(16)  COMMENT 'unit_ok unit_unknown unit_mismatch fx',
    sign_ok       TINYINT,
    pair_ok       TINYINT,
    score         DECIMAL(6,2),
    is_top        TINYINT,
    is_pick       TINYINT,
    PRIMARY KEY (rcept_no, field_key, period, cand_seq)
) ENGINE=InnoDB COMMENT='s08 후보 칸 — 본문 값과 같은 칸과 그 특징';

CREATE TABLE IF NOT EXISTS lb_doc (
    att_rcp_no    VARCHAR(14)  NOT NULL,
    att_dcm_no    VARCHAR(14)  NOT NULL,
    parse_status  VARCHAR(12)  COMMENT 'ok · no_stmt(재무제표 숫자 표 없음) · parse_fail',
    n_tables      SMALLINT,
    n_data_tables SMALLINT     COMMENT '숫자 칸 3개 이상 표',
    stmt_kinds    VARCHAR(40)  COMMENT '찾은 재무제표 순서 (BS,IS,CE,CF …)',
    notes_tbl_seq SMALLINT     COMMENT '첫 주석 표 순번',
    unit_scale    INT          COMMENT 'BS·IS 표에 가장 많은 단위',
    ccy           VARCHAR(4)   COMMENT 'KRW · FX',
    n_note_tables SMALLINT,
    has_restate   TINYINT      COMMENT "원문에 '재작성' 이 있음",
    label_ver     SMALLINT     NOT NULL,
    labeled_at    DATETIME     NOT NULL,
    PRIMARY KEY (att_rcp_no, att_dcm_no)
) ENGINE=InnoDB COMMENT='s08 첨부 문서 요약';

CREATE TABLE IF NOT EXISTS lb_stmt_table (
    att_rcp_no    VARCHAR(14)  NOT NULL,
    att_dcm_no    VARCHAR(14)  NOT NULL,
    tbl_seq       SMALLINT     NOT NULL,
    stmt_kind     VARCHAR(4)   NOT NULL,
    part_no       SMALLINT,
    title         VARCHAR(200) COMMENT '공백 뗀 제목',
    title_src     VARCHAR(8)   COMMENT 'p (글 블록) · table (표 앞 3행)',
    unit_scale    INT,
    ccy           VARCHAR(4),
    unit_raw      VARCHAR(20),
    unit_src      VARCHAR(8)   COMMENT 'table · text · block(같은 재무제표 앞 표)',
    n_rows        SMALLINT,
    n_cols        SMALLINT,
    n_nums        SMALLINT,
    period_cols   JSON         COMMENT '격자 열 → 기간',
    col_src       VARCHAR(8)   COMMENT 'header · inherit · fallback',
    header_rows   SMALLINT,
    PRIMARY KEY (att_rcp_no, att_dcm_no, tbl_seq)
) ENGINE=InnoDB COMMENT='s08 재무제표 본문 표 식별 결과';

CREATE TABLE IF NOT EXISTS lb_stmt_row (
    att_rcp_no    VARCHAR(14)  NOT NULL,
    att_dcm_no    VARCHAR(14)  NOT NULL,
    tbl_seq       SMALLINT     NOT NULL,
    row_seq       SMALLINT     NOT NULL,
    stmt_kind     VARCHAR(4),
    label_raw     VARCHAR(300),
    label_norm    VARCHAR(200),
    prefix        VARCHAR(40),
    indent        SMALLINT,
    ctx           VARCHAR(16),
    head_attr     VARCHAR(100),
    same_ord      SMALLINT,
    same_n        SMALLINT,
    val_t         DECIMAL(26,4) COMMENT '당기 열 값 x 표 단위 (원, 칸 부호 그대로)',
    val_t1        DECIMAL(26,4),
    text_t        VARCHAR(60),
    text_t1       VARCHAR(60),
    PRIMARY KEY (att_rcp_no, att_dcm_no, tbl_seq, row_seq)
) ENGINE=InnoDB COMMENT='s08 BS·IS·CI 표의 모든 행 (규칙 평가용)';

-- ── s09 라벨 검토 (세션 안 LLM 에이전트 판정 — 규칙 라벨과 구분해 둔다) ─────────────────
CREATE TABLE IF NOT EXISTS lb_review (
    rcept_no      VARCHAR(14)  NOT NULL,
    field_key     VARCHAR(250) NOT NULL,
    period        VARCHAR(8)   NOT NULL,
    bucket        CHAR(1)      NOT NULL COMMENT 'A 후보여럿·값다름 · B 못찾음·미분류 · C 못찾음·규칙원인 표본 · D 후보여럿·값같음 표본 · E 확정 라벨 표본',
    rule_status   VARCHAR(20)  COMMENT '검토 당시 lb_label.status',
    verdict       VARCHAR(20)  COMMENT 'pick · ambiguous · nested · form_error · cause · harmless · correct · wrong · unsure',
    pick_doc      VARCHAR(8),
    pick_tbl      SMALLINT,
    pick_row      SMALLINT,
    cause         VARCHAR(30),
    confidence    VARCHAR(8)   COMMENT 'high · medium · low (low = 사람 검토 대상)',
    note          VARCHAR(500),
    source        VARCHAR(60)  COMMENT '최종 판정 파일 이름 (logs/review/ 아래)',
    reviewed_at   DATETIME     NOT NULL,
    PRIMARY KEY (rcept_no, field_key, period)
) ENGINE=InnoDB COMMENT='정답 위치 라벨 LLM 검토 결과';
