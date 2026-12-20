/* 감사보고서 제출 공시 검증 · 양 시장 공통 계정 매칭 규칙 (2026-12)
 *
 * 1) 계정명·재무제표 종류·행 위치·귀속 문맥으로 후보 행을 먼저 정한다. 공시 금액은 후보 선택에 쓰지 않는다.
 * 2) 같은 점수의 후보가 여럿이면 당기·전기 값이 모두 같을 때만 하나로 본다(같은 금액이 반복 표시된 경우).
 * 3) 하단 단위서식은 같은 범위·기간의 상단 매핑(자본총계·자본금·세전손익·영업손익)을 재사용한다.
 * 4) 공시 본문의 직전 기간은 올해 감사보고서의 전기 열과 비교한다(작년 감사보고서·작년 공시 값은 참고).
 *    하단 단위서식의 과거 기간은 그 해 '감사보고서 제출' 공시와 대조하고, 다르면 그 해 감사보고서의 당기 열로 판단한다.
 * 5) 금융업처럼 여러 수익을 더해야 하는 매출액은 합계를 추정하지 않고 예외로 돌려준다.
 * 6) 손익 부호는 표 안의 계산(arithmeticSigns)으로 먼저 정하고, 계산이 안 될 때만 계정명('손실')으로 정한다.
 *
 * 시장별 화면은 재무제표를 [{label, current, prior, ...위치정보}] 행 목록으로 바꿔 resolve 에 넘긴다.
 */
const YooMatching = (() => {
  const PRETAX = '법인세비용차감전계속사업이익';
  const NET = '당기순이익';
  const PARENT_NET = '지배기업 소유주지분 순이익';
  const PARENT_EQUITY = '비지배지분 제외 자본총계';
  const NCI = '비지배지분';
  const CAPITAL = '자본금';
  const REVENUE = '매출액';
  const OPERATING = '영업이익';
  const parent = /지배(?:기업|회사|주주|지분)|모기업|모회사|연결(?:기업|회사)의?소유주|^소유주(?:지분|귀속)|(?:손실|이익|손익)소유주지분/;
  const nonControlling = /비지배|소수주주/;
  const comprehensiveTotal = /^(?:당기|연결|세후)*총?포괄(?:손익|이익|손실)|^(?!기타)[가-힣]*총포괄(?:손익|이익|손실)/;
  // 지배주주 귀속 행으로 볼 수 없는 이름(기타포괄손익 항목 등)
  const notAttribution = /환산|평가|재측정|확정급여|적립|변동|차익|차손|공정가치|위험회피|지분법자본/;
  // '소유주 당기순이익'과 '지배주주 당기순이익'에도 공백을 없애면 '주당'이 생긴다.
  const perShare = /(?:기본|희석)주당|주당(?!기(?:순|총포괄))/;
  const ownerHeader = /귀속|배분/;
  const partHeader = /^(?:연결)?(계속|중단)(?:영업|사업)(?:연결)?(?:당기|분기|반기)?(?:연결)?순?(?:이익|손익|손실)+.*(?:귀속|배분)$/;
  const netHeader = /^(?:연결)?(?:당기|분기|반기)?(?:연결)?총?순(?:이익|손익|손실).*(?:귀속|배분)|^(?:연결)?(?:당기|분기|반기)(?:연결)?(?:손익|이익|손실).*(?:귀속|배분)/;
  const netRule = /^(?:당기|연결|총)[가-힣]*(?:순이익|순손실|순손익)(?:손실|이익|계)?$/;
  const netExclude = /법인세|주당|계속|중단|포괄|비지배|지배|귀속|배분|조정|이자|금융|수수료|대손/;
  const pretaxRule = /^(?:(?:당기|연결|계속영업|계속사업(?:법인)?|계속))*법인세(?:비용)?차감(?:순전|전)(?:계속)?(?:사업|영업)?(?:당기)?(?:연결)?(?:순)?(?:이익|손실|손익|익)(?:손실|이익)?$/;
  const operatingRule = /^(?:연결)?영업(?:이익|손익|손실)(?:영업)?(?:이익|손실|손익)?(?:계)?$/;

  // 원래 검증 도구 별칭에 더해 실제 감사보고서(이전 개발자 전달 자료의 유형 W3·W4·W5·W17, B7)에서 확인한 표기.
  const aliases = {
    '자산총계': ['자산합계', '자산총액'],
    '부채총계': ['부채합계', '부채총액'],
    '자본총계': ['자본합계', '자본계', '총자본', '자기자본'],
    [OPERATING]: ['연결영업이익', '연결영업손익', '연결영업손실', '영업이익손실', '영업이익수익'],
    [REVENUE]: ['수익', '수익매출액', '영업수익매출', '영업수익매출액', '매출', '영업수익', '연결영업수익', '별도영업수익',
      '매출액및지분법손익', '매출액및지분법이익', '매출및지분법손익', '매출및지분법이익', '매출영업수익'],
    [PRETAX]: ['법인세차감전순이익', '법인세차감전순이익손실', '법인세차감전순손익', '법인세차감전순손실',
      '당기법인세차감전순이익', '법인세비용차감전계속영업이익', '법인세비용차감전계속영업이익손실',
      '법인세비용차감전계속영업손실', '계속영업법인세비용차감전순이익', '계속영업법인세비용차감전순이익손실',
      '세전계속영업손익', '법인세수익비용차감전순이익', '법인세비용수익차감전순손익'],
    [NET]: ['당기연결순이익', '당기연결순이익손실', '당기연결순손실', '연결순이익', '연결순손실', '연결당기순이익',
      '연결당기순이익손실', '연결당기순손실', '보고기간당기순이익', '기말순이익손실', '당순이익손실'],
    [PARENT_EQUITY]: ['지배기업소유주지분', '지배기업의소유주지분', '지배기업소유주에게귀속되는자본',
      '지배기업의소유주에게귀속되는자본', '지배기업소유주에게귀속되는지분', '지배기업지분', '지배주주지분', '지배기업주주지분',
      '지배주주자본', '지배회사지분', '지배기업소유지분', '지배기업의지분', '지배회사소유주지분', '지배기업소유주지분계'],
    [NCI]: ['비지배지분', '비지배주주지분', '비지배기업', '비지배지분합계', '비지배지분총계', '소수주주지분', '비지배지분귀속분',
      '비지배지분귀속자본', '비지배지분에귀속되는자본', '비지배주주에게귀속되는자본']
  };

  /* ── 계정명 정규화 ─────────────────────────────────────────────── */
  function stripNote(text) {
    return String(text ?? '').replace(/&cr;/gi, '')
      .replace(/\s*[(<\[（［]\s*주\s*(?:석\s*)?[:：]?\s*\d[\d\s,.~\-·ㆍ및]*[)>\]）］]/g, '')   // (주21) <주석 5,18> (주석 3,4)
      .replace(/\s*[(\[（［]\s*주석\s*[^)\]）］]*[)\]）］]/g, '')
      .replace(/\s*\(\s*[IVXⅠ-Ⅻ]+\s*[-+]\s*[IVXⅠ-Ⅻ][^)]*\)/g, '')                       // (I-II) 계산식
      .replace(/\s*\(\s*대손준비금[\s\S]*$/, '')                                         // 은행 조정이익 설명
      .replace(/\s*[(（]\s*\d+(?:\s*[,.~·]\s*\d+)*\s*[)）]\s*$/, '')                     // 끝의 (1,22) 주석 번호
      .replace(/\s+/g, ' ').trim();
  }
  function stripPrefix(text) {
    return String(text ?? '').replace(/&cr;/gi, '').trim()
      .replace(/^(?:[⑴-⒇]\s*|\d{1,2}\s+)(?=[가-힣])/, '')
      .replace(/^(?:[IVXivxlⅠ-Ⅻ]*[ivxl][IVXivxlⅠ-Ⅻ]*)\s*[.．]\s*(?=[가-힣(（])/, '')
      .replace(/^(?:(?:[Ⅰ-Ⅻⅰ-ⅻ]+|[IVXLCDM]+(?=[\s.,．、:)）\-]|[Ⅰ-Ⅻ]|[가-힣]))[Ⅰ-ⅫIVX]*\s*[.,．、:)）\-]*\s*(?=[가-힣(（])|[①-⑳]\s*|[(（]\s*\d+\s*[)）]\s*|\d+\s*[.)．]\s*(?=[^\d])|[가-하]\s*[.)．]\s*(?=[가-힣]))+/, '')
      .trim();
  }
  function label(text) {
    return stripPrefix(stripNote(text)).replace(/[\s\-·ㆍ•※:：\[\]()（）<>〈〉「」]/g, '')
      .replace(/^(?:\d+|[Ⅰ-ⅫIVX]+)[.．]/, '').replace(/\\+$/, '').replace(/이익순손실/g, '이익손실')
      .replace(/^법인세비용참감전/, '법인세비용차감전').replace(/^법인세비용차감전순손이익$/, '법인세비용차감전순이익')
      .replace(/^법인세비용차감전손손실$/, '법인세비용차감전손실').replace(/^(법인세비용차감전순이익|당기순이익)순실$/, '$1손실')
      .replace(/^당기순손이익손실$/, '당기순이익손실').replace(/^당기순순실$/, '당기순손실')
      .replace(/^당기순이익손실손실$/, '당기순이익손실').replace(/^당기손이익의귀속$/, '당기순이익의귀속')
      .replace(/^당기순순익의귀속$/, '당기순이익의귀속');
  }
  function numericText(value) {
    const raw = String(value ?? '').replace(/\s*[=＝_]{2,}\s*$/, '').trim().replace(/^(\(\d[\d,.]*\))\)$/, '$1');
    return /^[-–—]$/.test(raw) ? '0' : raw;
  }

  /* ── 손익 부호 ─────────────────────────────────────────────────── */
  function firstNetLine(rawLabel, current, prior, number) {
    const lines = value => String(value ?? '').split(/\r?\n/).map(x => x.trim()).filter(Boolean);
    const names = lines(rawLabel);
    if (names.length < 2 || !/^당기순(?:이익|손실|손익)(?:손실|이익)?$/.test(label(names[0]))) return null;
    const descriptions = names.slice(1);
    const adjustment = name => /준비금.*조정(?:이익|손익|손실)/.test(label(name));
    const amounts = [current, prior].map(lines);
    if (!amounts.every(group => group.length > 0 && group.every(v => number(numericText(v), true) !== null))) return null;
    const aligned = amounts.every(group => group.length === names.length) && descriptions.every(adjustment);
    const annotated = amounts.every(group => group.length === 1) && descriptions.some(adjustment) &&
      descriptions.every(name => adjustment(name) || /^(?:당기|전기)\s*[:：]\s*[-\d,.()\s]+원?[)]?$/.test(name));
    if (!aligned && !annotated) return null;
    return {label:names[0], current:amounts[0][0], prior:amounts[1][0]};
  }
  const signedFields = new Set([NET, PARENT_NET, PRETAX, OPERATING]);
  function signedAmount(field, source, amount, number, hint) {
    const parsed = number(numericText(amount), true);
    if (parsed === null || !signedFields.has(field)) return parsed;
    // 표 안의 금액 계산으로 방향을 정한 경우(arithmeticSigns): 계정명보다 계산을 따른다
    if (hint === 1 || hint === -1) {
      if (parsed === '0') return parsed;
      const abs = parsed.replace(/^-/, '');
      return hint < 0 ? '-' + abs : abs;
    }
    const n = label(source);
    // '지배기업의 소유주지분(손실)'처럼 '손실'이 괄호 안 표기에만 있으면 '괄호로 적히면 손실'이라는 뜻이라 손실 행이 아니다
    const outside = String(source ?? '').replace(/[(（]\s*손실\s*[)）]/g, '');
    if (!/손실/.test(label(outside))) return parsed;
    return /손실/.test(n) && !/이익|손익/.test(n) && !parsed.startsWith('-') && parsed !== '0' ? '-' + parsed : parsed;
  }

  /* ── 후보 고르기 ───────────────────────────────────────────────── */
  function valueKey(item, number) {
    return [item.unit ?? '', item.current, item.prior].map(v => number(numericText(v), true) ?? '').join('|');
  }
  function fromCandidates(candidates, number) {
    if (!candidates.length) return null;
    candidates.sort((a, b) => b.score - a.score || a.order - b.order);
    let top = candidates.filter(item => item.score === candidates[0].score);
    // 지배주주 순이익: 한 귀속 블록 안에서는 첫 행만 (이전 개발자 전달 자료의 제안 R1)
    if (top.some(item => item.block !== undefined)) {
      const seen = new Set();
      top = top.filter(item => !seen.has(item.block) && seen.add(item.block));
    }
    const found = top[0];
    const same = top.every(item => valueKey(item, number) === valueKey(found, number));
    const colValue = (item, col) => [item.unit ?? '', number(numericText(item[col]), true) ?? ''].join('|');
    const agreeColumns = ['current', 'prior'].filter(col => number(numericText(found[col]), true) !== null &&
      top.every(item => colValue(item, col) === colValue(found, col)));
    return {...found, ambiguous: top.length > 1 && !same, count: top.length, agreeColumns,
      reason: top.length > 1 && same ? [found.reason, '같은 금액의 행 반복'].filter(Boolean).join(' · ') : found.reason};
  }
  function financiallyStructured(rows) {
    const names = rows.map(r => label(r.label));
    const has = pattern => names.some(name => pattern.test(name));
    return (has(/순이자(?:손익|이익)|^이자수익$/) && has(/순수수료(?:손익|이익)|^수수료수익$/) &&
      has(/금융(?:상품|자산)관련|외환거래손익|기타영업손익|보험수익|신용손실충당|대손충당금전입/)) ||
      (has(/보험(?:서비스결과|수익|영업수익)/) && has(/재보험|보험금융|투자영업/)) ||
      (has(/^이자수익$/) && has(/^수수료수익$/) && has(/^배당금?수익$|금융상품|유가증권/));
  }

  /**
   * field: 공시 항목 이름 · rows: 같은 재무제표의 행(위에서 아래 순서)
   * base: 화면별 기본 별칭 · custom: 사용자가 지정한 항목명
   * number(text, decimal): 금액 문자열 해석 함수 (auditNumberText)
   * context: {balanceRows, equity, nci, netAliases}
   */
  // 총계 행 없이 '자산'·'부채'·'자본' 머리줄에 합계를 적는 서식(B5). 총계 행이 없을 때만 쓰고 재무상태표 검산으로 확인한다.
  const headerTotal = {'자산총계': '자산', '부채총계': '부채', '자본총계': '자본'};
  function resolve(field, rows, base = [], custom = [], number, context = {}) {
    if (field === PARENT_NET && !context.noLossSign) {
      return lossSectionSign(resolve(field, rows, base, custom, number, {...context, noLossSign: true}), rows, number, context);
    }
    if (rows.length && !rows.some(r => [r.current, r.prior].some(v => number(numericText(v), true) !== null))) {
      return {unresolved: true, missingTable: true, reason: '재무제표 표에서 금액 행을 찾지 못했습니다(표 구조 확인 필요).'};
    }
    const baseNames = new Set([field, ...base].map(label).filter(Boolean));
    const extraNames = new Set((aliases[field] || []).map(label).filter(n => n && !baseNames.has(n)));
    const customNames = new Set((custom || []).map(label).filter(Boolean));
    const netNames = new Set([NET, ...(aliases[NET] || []), ...(context.netAliases || [])].map(label).filter(Boolean));
    const valued = row => [row.current, row.prior].some(v => number(numericText(v), true) !== null);
    // A subtotal explicitly headed "중단영업" separates its attribution from the total net income below.
    const discontinued = field === NET || field === PARENT_NET
      ? rows.findLastIndex(row => /^중단(?:영업|사업)(?:(?:당기)?(?:순)?(?:손익|이익|손실))?(?:손실|이익)?$/.test(label(row.label))) : -1;
    const overallNet = discontinued < 0 ? -1 : rows.findIndex((row, i) => i > discontinued &&
      /^(?:연결)?(?:당기|연결당기|총당기)?순(?:이익|손익|손실)(?:손실|이익)?$/.test(label(row.label)) && valued(row));
    const decorated = (n, names) => [...names].some(k => n === '연결' + k || n === k + '합계' || n === k + '총계');
    const use = (row, score, reason, order, extra = {}) => ({...row, score, reason, order,
      current: numericText(row.current), prior: numericText(row.prior), ...extra});
    const nonzero = (r, col) => { const x = number(numericText(r[col]), true); return x !== null && x !== '0'; };
    // 지배주주 순이익: 고른 귀속 행의 한 기간이 '-'·빈칸인데 그 기간에 중단영업손익이 없으면, 앞선 계속영업 귀속의
    // 같은 이름 지배 행 값이 곧 전체 몫이다(예: 롤링스톤 — 전기에 중단영업이 없어 전체 귀속 칸을 비워 둠)
    const fillBlankParent = res => {
      if (!res || res.ambiguous || res.unresolved) return res;
      // 표를 읽을 때 '-'는 0으로 바뀌므로 0도 빈칸으로 본다(중단영업이 없는데 계속영업 몫만 있고 전체 몫이 0일 수는 없다)
      const blank = v => { const t = String(v ?? '').trim(); return !t || /^[-–—]$/.test(t) || number(numericText(t), true) === '0'; };
      const disc = rows.filter(r => /^(?:연결)?중단(?:영업|사업)(?:당기)?(?:순)?(?:이익|손익|손실)/.test(label(r.label)) && !/귀속|배분/.test(label(r.label)));
      if (!disc.length) return res;
      const filled = {};
      for (const col of ['current', 'prior']) {
        if (!blank(res[col]) || disc.some(r => nonzero(r, col))) continue;
        // 고른 행보다 앞에서 '계속영업 … 귀속' 머리줄 아래에 있는 같은 이름의 지배 행
        const at = rows.findIndex(r => r.ti === res.ti && r.ri === res.ri && (r.statementKey ?? null) === (res.statementKey ?? null));
        let inCont = false;
        const earlier = [];
        rows.slice(0, at < 0 ? 0 : at).forEach(r => {
          const n = label(r.label);
          if (/(?:귀속|배분)$/.test(n)) { inCont = /^(?:연결)?계속(?:영업|사업)/.test(n); return; }
          if (inCont && n === label(res.label) && nonzero(r, col)) earlier.push(r);
        });
        if (earlier.length === 1) filled[col] = earlier[0][col];
      }
      if (!Object.keys(filled).length) return res;
      return {...res, ...filled, reason: [res.reason, `${Object.keys(filled).map(c => c === 'current' ? '당기' : '전기').join('·')}는 전체 귀속 칸이 비어 있고 중단영업손익이 없어 계속영업 귀속의 지배 몫을 씀`].filter(Boolean).join(' · ')};
    };
    const preferredCapital = rows.some(r => /^우선주(?:자본금|납입자본)$/.test(label(r.label)) && ['current', 'prior'].some(col => nonzero(r, col)));

    function namedRows(name) {
      const found = [];
      let block = -1, inNet = false, inComprehensive = false, lastNet = null, sameTotal = false, inPart = false;
      // '계속영업…의 귀속'과 '중단영업…의 귀속' 구간이 둘 다 있으면 그 안의 지배 행은 부분 귀속이라 단독 후보가 아니다
      // (뒤에 전체 '당기순이익의 귀속'이 있으면 그것을, 없으면 두 구간 합산 규칙을 쓴다. 예: 코퍼스코리아, 모두투어)
      const partHeads = name === PARENT_NET ? rows.map(r => label(r.label)).filter(n => partHeader.test(n)) : [];
      const useParts = partHeads.some(n => /^계속/.test(n)) && partHeads.some(n => /^중단/.test(n));
      const sameValues = (a, b) => a && b && ['current', 'prior'].every(col => {
        const x = number(numericText(a[col]), true), y = number(numericText(b[col]), true);
        return x !== null && x === y;
      });
      // 주당이익 구간: 금액이 없는 '주당' 머리줄(예: 'XVIII. 주당순손익') 아래의 '당기순이익' 행은 주당 금액이라
      // 당기순이익 후보가 아니다. 다음 표·다음 재무제표나 로마숫자 번호가 붙은 새 구간이 나오면 구간이 끝난다.
      // (주당이익 다음에 지배·비지배 귀속을 적는 회사가 있어 지배주주 순이익에는 적용하지 않는다)
      let inPerShare = false, previousBlock;
      rows.forEach((row, order) => {
        const n = label(row.label);
        if (!n) return;
        const blockKey = row.statementKey ?? row.ti;
        if ((previousBlock !== undefined && blockKey !== previousBlock) ||
            /^\s*(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]+|[IVXL]+)\s*[.．]/.test(String(row.label ?? ''))) inPerShare = false;
        previousBlock = blockKey;
        if (perShare.test(n) && n.length <= 20 && !valued(row)) inPerShare = true;
        if (inPerShare && name === NET && !perShare.test(n)) return;
        if (name === PARENT_NET) {
          if (useParts && partHeader.test(n)) { inPart = true; inNet = true; inComprehensive = false; block++; return; }
          const isNet = (netNames.has(n) || (netRule.test(n) && !netExclude.test(n))) && !parent.test(n);
          if (isNet || netHeader.test(n)) {
            inPart = false;
            if (!(netHeader.test(n) && inNet && !inComprehensive)) block++;
            inNet = true; inComprehensive = false; sameTotal = false;
            if (isNet && valued(row)) lastNet = row;
            return;
          }
          // 기타포괄손익이 없어 총포괄이익이 당기순이익과 같으면, 뒤따르는 귀속은 당기순이익의 귀속과 같다
          if (comprehensiveTotal.test(n) && !ownerHeader.test(n) && sameValues(row, lastNet)) { sameTotal = true; return; }
          if (comprehensiveTotal.test(n) || (/포괄/.test(n) && ownerHeader.test(n))) {
            if (!(sameTotal && ownerHeader.test(n))) { inComprehensive = true; sameTotal = false; }
            inPart = false;
            return;
          }
          if (inPart) return;
          if (!valued(row) || nonControlling.test(n) || !parent.test(n) || notAttribution.test(n) || perShare.test(n) || /계속|중단|포괄|배당|조정|자본|부채/.test(n)) return;
          const explicit = /순(?:이익|손익|손실)/.test(n);
          const explicitNetAfterCI = /당기순(?:이익|손익|손실)/.test(n) && !/포괄|조정/.test(n);
          let score = 0;
          if (customNames.has(n) && !inComprehensive) score = 200;
          else if (explicit && (!inComprehensive || explicitNetAfterCI)) score = 110;
          else if (inNet && !inComprehensive) score = 100;
          if (score) found.push(use(row, score, score === 100 ? (sameTotal ? '총포괄이익 = 당기순이익 · 귀속 구간' : '당기순이익 귀속 구간') : '', order, {block: inNet ? block : -1}));
          return;
        }
        if (!valued(row)) return;
        let score = 0, reason = '';
        if (customNames.has(n)) score = 200;
        else if (baseNames.has(n) || extraNames.has(n)) {
          score = baseNames.has(n) ? 100 : 95;
          if (name === PRETAX && /계속/.test(n)) score += 5;
        } else if (decorated(n, customNames)) score = 80;
        else if (decorated(n, new Set([...baseNames, ...extraNames])) && !(name === CAPITAL && /우선주|보통주/.test(n))) score = 70;
        else if (headerTotal[name] === n) { score = 55; reason = '머리줄 합계'; }
        else if (name === CAPITAL && !preferredCapital && /^보통주자본금$/.test(n)) { score = 65; reason = '대체계정 보통주자본금'; }
        // '납입자본' 아래 '보통주납입자본'과 '(보통주)주식발행초과금'이 나뉘어 있으면 보통주납입자본이 자본금이다(예: 삼성에스디에스, 티비에이치글로벌)
        else if (name === CAPITAL && !preferredCapital && n === '보통주납입자본' &&
                 rows.some(r => /^(?:보통주)?주식발행초과금$/.test(label(r.label)))) { score = 65; reason = "'납입자본' 아래 보통주납입자본(주식발행초과금은 별도 행)"; }
        // '납입자본'(자본금 + 주식발행초과금 등의 묶음) 아래에 '납입자본금' 하위 행이 따로 있으면 그 하위 행이 자본금이다
        else if (name === CAPITAL && n === '납입자본금' && rows.some((r, i) => i < order && label(r.label) === '납입자본' && valued(r))) {
          score = 62; reason = '납입자본 묶음 아래의 납입자본금 행';
        }
        else if (name === CAPITAL && /^납입자본금?$/.test(n)) { score = 60; reason = '대체계정 납입자본'; }
        else if (name === PARENT_EQUITY && parent.test(n) && !nonControlling.test(n) &&
                 /(?:지분|자본)(?:합계|총계)?$/.test(n) && !/순이익|손익|배당|자본금|자본잉여금|기타자본/.test(n)) score = 90;
        // '계속'이 든 표기는 목록에 없어도 전체 세전이익보다 앞세운다(SK케미칼 2022년: '법인세비용차감전계속영업순이익'과 '법인세비용차감전순이익'이 함께 있음)
        else if (name === PRETAX && pretaxRule.test(n)) { score = /계속/.test(n) ? 104 : 70; reason = '계정명 규칙으로 식별'; }
        else if (name === PRETAX && /^법인세비용차감순(?:이익손실|이익|손실)$/.test(n) &&
                 /^법인세(?:비용|수익)(?:비용|수익)?$/.test(label(rows[order + 1]?.label))) {
          score = 70; reason = '법인세비용 행 앞의 세전손익';
        }
        else if (name === NET && netRule.test(n) && !netExclude.test(n)) { score = 70; reason = '계정명 규칙으로 식별'; }
        else if (name === OPERATING && operatingRule.test(n)) { score = 70; reason = '계정명 규칙으로 식별'; }
        else if (name === OPERATING && n === '영업수익손실' && /^(?:판매비와관리비|판매비및관리비|판매관리비|판관비)$/.test(label(rows[order - 1]?.label)) &&
                 rows.slice(0, order).some(r => /^(?:매출액|매출|영업수익)$/.test(label(r.label)) && valued(r))) {
          score = 70; reason = '매출과 판매비와관리비 아래의 영업손익';
        }
        else if (name === NET && netHeader.test(n) && !parent.test(n)) { score = 55; reason = '귀속 머리줄의 합계'; }
        if (score) found.push(use(row, score, reason, order));
      });
      if (overallNet >= 0 && name === PARENT_NET) {
        const overall = found.filter(row => row.order > overallNet && row.order <= overallNet + 3);
        if (overall.length && overall.some(row => found.some(earlier => earlier.order < overallNet && label(earlier.label) === label(row.label)))) {
          return fillBlankParent(fromCandidates(overall, number));
        }
      }
      if (overallNet >= 0 && name === NET && found.some(row => row.order < overallNet)) {
        const overall = found.find(row => row.order === overallNet);
        if (overall) return fromCandidates([overall], number);
      }
      // 영업이익·세전이익 후보가 금액이 다르게 둘 이상이면 손익계산서 순서로 고른다.
      // 영업이익은 법인세비용차감전이익 행보다 앞, 세전이익은 법인세비용 행보다 앞에 있어야 한다(예: CG인바이츠의 뒤쪽 '영업이익'은 오타).
      if ((name === OPERATING || name === PRETAX) && found.length > 1) {
        const first = fromCandidates(found.map(r => ({...r})), number);
        if (first?.ambiguous) {
          const taxRow = rows.findIndex(r => /^법인세(?:비용|수익)/.test(label(r.label)) && !/차감/.test(label(r.label)));
          const pretaxRow = rows.findIndex(r => /법인세(?:비용)?차감(?:순)?전/.test(label(r.label)));
          const limit = name === OPERATING ? (pretaxRow >= 0 ? pretaxRow : taxRow) : taxRow;
          const kept = limit >= 0 ? found.filter(r => r.order < limit) : [];
          if (kept.length && kept.length < found.length) {
            const pick = fromCandidates(kept.map(r => ({...r})), number);
            if (pick && !pick.ambiguous) return {...pick, reason: [pick.reason, name === OPERATING ? '손익계산서 순서상 위치(세전이익 행 앞)' : '손익계산서 순서상 위치(법인세비용 행 앞)'].filter(Boolean).join(' · ')};
          }
        }
      }
      const picked = name === PARENT_NET ? fillBlankParent(fromCandidates(found, number)) : fromCandidates(found, number);
      // 귀속 구간이 두 번 나와 금액이 다른 경우, 두 구간의 금액이 같은 열(예: 당기)은 그대로 확정하고, 나머지 열은 아래 자본변동표 대조로 가리며 그래도 안 되면 '찾지 못함'으로 둔다(예: 퀀텀레일)
      if (name === PARENT_NET && picked?.ambiguous && picked.agreeColumns?.includes('current')) {
        const open = ['current', 'prior'].filter(col => !picked.agreeColumns.includes(col));
        // 두 구간의 금액이 다른 기간은 같은 보고서 자본변동표 '당기순이익' 줄의 지배 소계로 어느 구간이 맞는지 가린다
        // (퀀텀레일 2024년: 당기순이익 바로 아래 구간은 비지배 '-', 귀속 구간과 자본변동표는 지배 −160.8억·비지배 −2.1억)
        const eq = parentFromEquity(rows, number, context.netAliases, context.equityChanges);
        const settled = {};
        if (eq) for (const col of open) {
          const target = number(numericText(eq[col]), true);
          if (target === null) continue;
          const hits = found.filter(item => { const x = number(numericText(item[col]), true); return x !== null && Math.abs(Number(x) - Number(target)) <= 2; });
          if (hits.length) settled[col] = hits[0][col];
        }
        const left = open.filter(col => !(col in settled));
        const notes = Object.keys(settled).map(col => `${col === 'current' ? '당기' : '전기'}는 자본변동표 당기순이익 줄의 지배 소계와 같은 귀속 구간 값`);
        return {...picked, ...settled, ambiguous: false,
          reason: [picked.reason, '귀속 구간 반복 · 금액이 같은 기간은 그대로 씀', ...notes].filter(Boolean).join(' · '),
          unresolvedColumns: left,
          columnReason: '감사보고서에 당기순이익 귀속 구간이 두 번 나오고 이 기간 금액이 서로 달라 확정하지 못했습니다.'};
      }
      return picked;
    }

    const direct = namedRows(field);
    // 자본금: '납입자본' 같은 대체 후보보다 '보통주자본금 + 우선주자본금' 두 줄 합산을 먼저 쓴다(예: APS)
    const commonAndPreferred = field === CAPITAL && rows.some((r, i) => label(r.label) === '보통주자본금' && valued(r) &&
      label(rows[i + 1]?.label) === '우선주자본금' && valued(rows[i + 1]));
    if (field === CAPITAL && direct && !direct.ambiguous && /^납입자본금?$/.test(label(direct.label)) && context.equityChanges) {
      const fromEquity = capitalFromEquity(context.equityChanges, rows, number, direct);
      if (fromEquity) return fromEquity;
    }
    // 연결 재무상태표에 '납입자본'만 있으면, 연결 자본금 = 지배회사 자본금이므로 같은 공시 별도 재무상태표의 자본금 행을 쓴다
    // (별도도 납입자본뿐이거나 표시 단위가 다르면 쓰지 않는다. 예: 금강공업, 경동나비엔)
    if (field === CAPITAL && direct && !direct.ambiguous && /^납입자본금?$/.test(label(direct.label)) && context.separateRows?.length) {
      const sep = resolve(CAPITAL, context.separateRows, base, custom, number, {});
      if (sep && !sep.ambiguous && !sep.unresolved && sep.stmt !== 'SE' && !/^납입자본금?$/.test(label(sep.label)) && (sep.unit ?? '') === (direct.unit ?? '')) {
        return {...sep, evidenceSource: 'sep',
          reason: `연결 재무상태표에 자본금 행 없음('${String(direct.label).trim()}') · 연결 자본금 = 지배회사 자본금 → 별도 재무상태표 '${String(sep.label).trim()}' 행` + (sep.reason ? ` (${sep.reason})` : '')};
      }
    }
    if (direct && !(commonAndPreferred && direct.score <= 62)) return direct;

    if (field === OPERATING || field === REVENUE) {
      const candidates = [];
      rows.forEach((row, order) => {
        const n = label(row.label), previous = label(rows[order - 1]?.label);
        if (!valued(row)) return;
        if (field === OPERATING && n === '정상영업손익' && /^판매비(?:와|및)관리비$/.test(previous)) {
          candidates.push(use(row, 70, '판매비와관리비 아래의 영업손익', order));
        } else if (field === OPERATING && /^영업총(?:이익|손익|손실)$/.test(n) && previous === '영업비용' &&
                   label(rows[order - 2]?.label) === '영업수익') {
          candidates.push(use(row, 70, '영업수익과 영업비용 아래의 영업손익', order));
        } else if (field === REVENUE && n === '영업수익배당금수익' && label(rows[order + 1]?.label) === '영업비용') {
          candidates.push(use(row, 70, '영업비용 앞의 영업수익', order));
        }
      });
      if (candidates.length) return fromCandidates(candidates, number);
    }

    if (field === '자본총계') {
      const assets = resolve('자산총계', rows, [], [], number);
      const liabilities = resolve('부채총계', rows, [], [], number);
      const position = row => row.ri ?? row.row;
      const candidates = rows.filter((row, i) => {
        const total = rows[i + 1];
        const heading = rows.findLastIndex((r, j) => j < i && label(r.label) === '자본');
        if (row.label || heading < 0 || !/^부채(?:와|및)?자본(?:총계|합계)$/.test(label(total?.label)) ||
            row.ti !== total.ti || position(total) !== position(row) + 1 ||
            ![assets, liabilities, rows[heading], total].every(r => r && r.unit === row.unit && r.ti === row.ti) ||
            position(liabilities) >= position(rows[heading])) return false;
        return ['current', 'prior'].every(col => {
          const a = number(numericText(assets[col]), true);
          const e = number(numericText(row[col]), true);
          return a !== null && e !== null && a === number(numericText(total[col]), true) && subtract(a, liabilities[col], number) === e;
        });
      });
      if (candidates.length === 1 && !assets.ambiguous && !liabilities.ambiguous) {
        return {...candidates[0], label: '자본 소계 (원문 계정명 공란)', reason: '자본 구간 마지막 행 · 부채와 자본 총계 바로 위'};
      }
    }

    if (field === CAPITAL) {
      const firstEquity = rows.findIndex(r => label(r.label) === '자본');
      const equityRows = firstEquity >= 0 ? rows.slice(firstEquity + 1) : [];
      const common = equityRows.filter(r => label(r.label) === '보통주자본금' && valued(r));
      const preferred = equityRows.filter(r => label(r.label) === '우선주자본금' && valued(r));
      if (common.length === 1 && preferred.length === 1 && equityRows.indexOf(preferred[0]) === equityRows.indexOf(common[0]) + 1 && common[0].unit === preferred[0].unit) {
        const sum = col => {
          const part = number(numericText(preferred[0][col]), true);
          return part === null ? null : subtract(common[0][col], part.startsWith('-') ? part.slice(1) : '-' + part, number);
        };
        return {...common[0], label: common[0].label + ' + ' + preferred[0].label, current: sum('current'), prior: sum('prior'),
          reason: '보통주자본금 + 우선주자본금', sourceLabels: [common[0].label, preferred[0].label], secondRow: preferred[0]};
      }
      const ordinary = equityRows.filter((r, i) => label(r.label) === '보통주' && valued(r) &&
        (label(equityRows[i + 1]?.label) === '주식발행초과금' || (i === 0 && label(equityRows[i + 1]?.label) === '자본잉여금')));
      if (ordinary.length === 1 && !equityRows.some(r => /^우선주/.test(label(r.label)))) {
        return {...ordinary[0], reason: '재무상태표 자본 구간의 보통주'};
      }
      if (direct) return direct;
      // '자본' 머리줄 바로 아래 첫 행이 다시 '자본'이고 그 다음이 자본잉여금이면, 그 행은 자본금(원문 표기 축약)
      const first = equityRows[0], next = equityRows[1];
      if (firstEquity >= 0 && !valued(rows[firstEquity]) && first && label(first.label) === '자본' && valued(first) &&
          next && /^(자본잉여금|주식발행초과금)$/.test(label(next.label)) &&
          !rows.some(r => /자본금$/.test(label(r.label)) && valued(r))) {
        return {...first, reason: "'자본' 머리줄 아래 첫 행(자본잉여금 앞)의 '자본' = 자본금"};
      }
    }

    if (field === PARENT_NET || field === NET) {
      // R17: 손익계산서에 지배·비지배 귀속 구분이 없고 재무상태표의 비지배지분도 0이면 당기순이익 전액이 지배기업 몫
      const zero = r => ['current', 'prior'].every(col => !nonzero(r, col));
      const nciRows = rows.filter(r => nonControlling.test(label(r.label)));
      const nciIncome = nciRows.some(r => !zero(r));
      const nciBalance = (context.balanceRows || []).some(r => nonControlling.test(label(r.label)) && !zero(r));
      const split = rows.some(r => {
        const n = label(r.label);
        return valued(r) && parent.test(n) && !nonControlling.test(n) && !perShare.test(n) && !/포괄|조정/.test(n);
      }) && !(nciRows.length && nciRows.every(zero));
      if (field === NET) {
        if (context.balanceRows?.length && !nciIncome && !nciBalance) {
          const p = namedRows(PARENT_NET);
          if (p && !p.ambiguous && /순이익|순손실|순손익/.test(label(p.label))) return {...p, reason: '비지배지분 귀속액 없음 · 지배주주 당기순이익'};
        }
        return null;
      }
      if (!split && !nciIncome && !nciBalance && context.balanceRows?.length) {
        const net = resolve(NET, rows, context.netAliases || [], [], number);
        if (net && !net.ambiguous && !net.unresolved) return {...net, reason: nciRows.length ? '비지배지분 귀속액 0 · 당기순이익' : '귀속 구분 없음 · 당기순이익'};
      }
      const summed = splitParent(rows, number, valued);
      if (summed) return summed;
      // 두 규칙을 모두 시도해 더 많은 기간을 확정하는 쪽을 쓴다(예: 진영 — 전기는 비지배 0, 당기는 총포괄 = 당기순이익)
      const noNci = zeroNciByComprehensive(rows, number, valued, context.netAliases, context.balanceRows);
      const ciParent = parentFromComprehensive(rows, number, valued, context.netAliases);
      // 확정한 기간 수가 같으면 당기를 확정한 쪽(전기는 과거 공시와 대조하므로)
      const open = r => (r.unresolvedColumns || []).length * 2 + ((r.unresolvedColumns || []).includes('current') ? 1 : 0);
      if (noNci && ciParent) return open(ciParent) < open(noNci) ? ciParent : noNci;
      if (noNci) return noNci;
      if (ciParent) return ciParent;
      const byEquity = zeroNciByEquityChanges(rows, number, context.netAliases, context.equityChanges);
      if (byEquity) return byEquity;
      const fromEquity = parentFromEquity(rows, number, context.netAliases, context.equityChanges);
      if (fromEquity) return fromEquity;
      const splitUnder = rows.some((r, i) => parent.test(label(r.label)) && !nonControlling.test(label(r.label)) && !valued(r) &&
        rows.slice(i + 1, i + 3).some(x => /^계속(?:영업|사업)/.test(label(x.label)) && valued(x)));
      if (splitUnder || rows.some(r => parent.test(label(r.label)) && /계속|중단/.test(label(r.label)))) {
        return {unresolved: true, reason: '지배기업 귀속 순이익이 계속·중단영업으로 나뉘어 있음'};
      }
      return null;
    }
    if (field === PARENT_EQUITY) {
      // 상단 자본총계 행을 재사용하고 같은 재무상태표에서 비지배지분만 찾아 차감한다.
      const equity = context.equity;
      if (!equity || equity.ambiguous || equity.unresolved) return null;
      const nci = context.nci !== undefined ? context.nci : resolve(NCI, rows, context.nciAliases || [], [], number);
      if (!nci) {
        // '비지배지분부채'처럼 부채로 분류된 비지배지분은 자본에서 뺄 대상이 아니다
        // 비지배지분 행은 있지만 금액이 모두 비어 있거나 0이면 비지배지분은 0이다
        const nciLike = rows.filter(r => nonControlling.test(label(r.label)) && !/부채/.test(label(r.label)));
        if (nciLike.length && nciLike.every(r => ['current', 'prior'].every(col => !nonzero(r, col)))) {
          return {...equity, reason: '비지배지분 금액 없음(0) · 자본총계'};
        }
        // 금액이 있는 비지배 행이 사실상 하나(같은 금액 반복 포함)면 그 행을 비지배지분으로 쓴다(예: 'I. 비지배기업의 소유지분')
        const valuedNci = nciLike.filter(r => ['current', 'prior'].some(col => nonzero(r, col)));
        const key = r => ['current', 'prior'].map(col => number(numericText(r[col]), true) ?? '').join('|');
        if (valuedNci.length && valuedNci.every(r => key(r) === key(valuedNci[0])) && (equity.unit ?? '') === (valuedNci[0].unit ?? '')) {
          const only = valuedNci[0];
          return {...equity, current: subtract(equity.current, only.current, number), prior: subtract(equity.prior, only.prior, number),
            reason: '상단 자본총계 − 비지배지분(금액이 있는 유일한 비지배 행)', sourceLabels: [equity.label, only.label], secondRow: only};
        }
        if (nciLike.length) return null;
        return {...equity, reason: '비지배지분 행 없음 · 자본총계'};
      }
      if (nci.ambiguous || (equity.unit ?? '') !== (nci.unit ?? '')) return null;
      return {...equity, current: subtract(equity.current, nci.current, number), prior: subtract(equity.prior, nci.prior, number),
        reason: '상단 자본총계 − 비지배지분', sourceLabels: [equity.label, nci.label], secondRow: nci};
    }
    if (field === REVENUE && financiallyStructured(rows)) {
      return {exception: true, reason: '금융업 영업수익 합산 예외 · 구성 계정과 공시 산식 확인 필요'};
    }
    return null;
  }

  /**
   * 지배기업 몫이 계속영업·중단영업 두 줄로만 적힌 경우 두 줄을 더한다(당기순이익 귀속 구간 안에서만).
   *  ① '지배기업의 소유주'(금액 없음) 바로 아래 '계속영업…'·'중단영업…' 두 줄
   *  ② '지배기업 소유주 계속영업손익'·'지배기업 소유주 중단영업손익' 두 행
   */
  /** 총포괄손익의 귀속에서 비지배지분이 비어 있고 지배 몫이 총포괄손익 전체와 같으면, 그 열은 비지배지분이 없는 것이므로
   *  지배주주 순이익 = 당기순이익이다. 근거가 없는 열은 unresolvedColumns로 남겨 '찾지 못함'을 유지한다. */
  function zeroNciByComprehensive(rows, number, valued, netAliases, balanceRows) {
    let start = rows.findIndex(r => { const n = label(r.label); return /포괄/.test(n) && ownerHeader.test(n) && !valued(r); });
    const section = [];
    let headless = null;
    if (start >= 0) {
      for (let i = start + 1; i < rows.length; i++) {
        const r = rows[i], n = label(r.label);
        if (!valued(r) || /주당|귀속|배분/.test(n)) { if (section.length) break; continue; }
        section.push(r);
      }
    } else {
      // 머리줄 없이 총포괄손익 행 바로 아래에 지배 몫(과 비지배 몫)을 적는 서식(예: 에이텍 'XI. 총포괄손익' → '지배기업소유주지분')
      start = rows.findIndex((r, i) => { const n = label(r.label), next = label(rows[i + 1]?.label);
        return comprehensiveTotal.test(n) && !ownerHeader.test(n) && !parent.test(n) && valued(r) && parent.test(next) && !nonControlling.test(next) && valued(rows[i + 1]); });
      if (start < 0) return null;
      headless = rows[start];
      for (let i = start + 1; i < rows.length; i++) {
        const r = rows[i], n = label(r.label);
        if (!valued(r) || perShare.test(n) || /주당/.test(n) || !(parent.test(n) || nonControlling.test(n))) break;
        section.push(r);
      }
    }
    const own = section.filter(r => parent.test(label(r.label)) && !nonControlling.test(label(r.label)));
    const nciRow = section.filter(r => nonControlling.test(label(r.label)));
    // 비지배 행이 있으면 지배·비지배 두 줄, 없으면 지배 한 줄만 있는 귀속 구간이어야 한다
    if (own.length !== 1 || nciRow.length > 1 || section.length !== own.length + nciRow.length) return null;
    const totals = headless ? [headless] : rows.slice(0, start).filter(r => { const n = label(r.label); return comprehensiveTotal.test(n) && !ownerHeader.test(n) && valued(r); });
    if (!totals.length) return null;
    const total = totals[totals.length - 1];
    const net = resolve(NET, rows, netAliases || [], [], number);
    if (!net || net.ambiguous || net.unresolved) return null;
    const num = (r, col) => number(numericText(r[col]), true);
    const nonzero = (r, col) => { const v = num(r, col); return v !== null && Number(v) !== 0; };
    const allNci = [...rows, ...(balanceRows || [])].filter(r => nonControlling.test(label(r.label)) && !/부채/.test(label(r.label)));
    const ok = col => {
      const p = num(own[0], col), t = num(total, col);
      return nonzero(own[0], col) && p !== null && t !== null && Math.abs(Number(p) - Number(t)) <= 2 &&
        allNci.every(r => !nonzero(r, col)) && num(net, col) !== null;
    };
    const good = ['current', 'prior'].filter(ok);
    if (!good.length) return null;
    return {...net, reason: (nciRow.length ? '총포괄손익 귀속에 비지배지분 없음' : '총포괄손익 귀속에 지배기업 몫만 있음') + '(지배 몫 = 총포괄손익) · 지배주주 순이익 = 당기순이익',
      unresolvedColumns: ['current', 'prior'].filter(c => !good.includes(c)),
      columnReason: '감사보고서에서 대응 항목을 찾지 못했습니다. 이 기간은 비지배지분 귀속액이 있어 당기순이익을 지배 몫으로 볼 수 없습니다.'};
  }
  /** 기타포괄손익이 없어 당기순이익 = 총포괄손익인 열은, 총포괄손익의 지배기업 몫이 곧 지배주주 순이익이다.
   *  귀속 구간 머리줄이 있는 서식과 '총포괄손익, 지배기업의 소유주에게 귀속되는 지분'처럼 행 이름에 적힌 서식을 모두 본다.
   *  검산: 지배 몫(+ 비지배 몫) = 총포괄손익. 기타포괄손익이 있는 열은 unresolvedColumns로 남긴다. */
  /** '당기순손실', '당기순손실(이익)의 귀속'처럼 손실을 먼저 쓰는 구간에서는 손실을 괄호 없이 양수로 적는다.
   *  그 구간에서 고른 지배 행(이름에 손실·이익이 없는 '지배기업 소유주지분' 등)은 부호를 뒤집는다(예: 비트맥스, 금양).
   *  같은 보고서의 당기순이익 행도 '당기순손실'로 양수를 적었을 때만 뒤집는다(문서 전체가 같은 방식인지 확인). */
  function lossSectionSign(r, rows, number, context) {
    if (!r || r.unresolved || r.ambiguous || r.exception || r.stmt === 'SE' || r.secondRow || r.evidenceSource) return r;
    const own = label(r.label);
    if (/손실|이익|손익/.test(own)) return r;
    const at = rows.findIndex(x => (x.ti !== undefined && x.ti === r.ti && x.ri === r.ri) || (x.row !== undefined && x.row === r.row && x.statementKey === r.statementKey));
    if (at < 0) return r;
    const lossFirst = n => { const i = n.indexOf('손실'), j = n.search(/이익|손익/); return i >= 0 && (j < 0 || i < j); };
    let head = null;
    for (let i = at - 1; i >= 0; i--) {
      const n = label(rows[i].label);
      if (/포괄/.test(n)) return r;
      if (netHeader.test(n) || ((netRule.test(n) || netNamesOf(context).has(n)) && !netExclude.test(n))) { head = n; break; }
    }
    if (!head || !lossFirst(head)) return r;
    const net = resolve(NET, rows, context.netAliases || [], [], number);
    if (!net || net.ambiguous || net.unresolved || !lossFirst(label(net.label))) return r;
    // 문서 방식 확인: 당기 열의 당기순손실이 괄호 없는 양수일 때만 '손실을 양수로 적는 문서'로 본다(괄호로 적었으면 이미 부호가 있음. 예: 삼부토건)
    // 그다음 기간마다 당기순손실 행과 지배 행이 모두 괄호 없는 양수일 때만 뒤집는다(지배 행이 이미 괄호(음수)면 그대로)
    const positive = v => { const x = number(numericText(v), true); return x !== null && x !== '0' && !x.startsWith('-'); };
    if (!positive(net.current)) return r;
    const cols = ['current', 'prior'].filter(col => positive(net[col]) && positive(r[col]));
    if (!cols.length) return r;
    const flip = v => { const x = number(numericText(v), true); return x === null ? v : '-' + x; };
    return {...r, current: cols.includes('current') ? flip(r.current) : r.current, prior: cols.includes('prior') ? flip(r.prior) : r.prior,
      reason: [r.reason, `'${head}' 구간은 손실을 양수로 적어 부호를 반영`].filter(Boolean).join(' · ')};
  }
  const netNamesOf = context => new Set([NET, ...(aliases[NET] || []), ...(context.netAliases || [])].map(label).filter(Boolean));

  /* ── 자본변동표(행 × 열 표) ─────────────────────────────────────
   * grid: 위에서 아래 순서의 [{head, vals, pos}]. head는 병합 칸을 펼쳐 같은 글자를 채운 머리글용 셀,
   * vals는 값(병합 칸은 첫 칸만), pos는 화면이 근거 칸을 찾을 위치(코스닥 {ti, ri}, 유가 {row}).
   * 열 이름은 머리글 행을 위에서 아래로 이은 경로(예: '지배기업소유주지분>자본금')다. */
  const seText = v => String(v ?? '').replace(/\s+/g, '');
  const seNumeric = v => { const t = seText(v); return (/\d{1,3}(?:,\d{3})+/.test(t) || /^\(?\d+\)?$/.test(t)) && !/년|월|일|\.\d{2}\.|기$/.test(t); };
  const seWord = /자본금|잉여금|자본조정|기타포괄|기타자본|이익|결손|합계|총계|비지배|지배|소계|구분|과목|자본/;
  function equityTable(grid) {
    if (!Array.isArray(grid) || !grid.length) return null;
    const header = [], rows = [];
    let closed = false;
    for (const g of grid) {
      const head = (g.head || g.vals || []).map(seText), vals = g.vals || [];
      // 숫자 없는 줄: 자본 구성 단어가 셋 이상이면 머리글, 머리글이 시작된 뒤 바로 이어지는 줄도 머리글(3단 머리글의 마지막 줄 등)
      const isHead = !vals.slice(1).some(seNumeric) && (head.filter(x => seWord.test(x)).length >= 3 || (header.length > 0 && !closed && head.slice(1).some(Boolean)));
      if (isHead) { if (!closed) header.push(head); continue; }   // 쪽이 바뀌며 반복되는 머리글은 건너뛴다
      if (header.length) closed = true;
      if (header.length && vals.some(x => seText(x))) rows.push({label: String(vals[0] || head[0] || '').trim(), vals, pos: g.pos || null});
    }
    if (!header.length || !rows.length) return null;
    const width = Math.max(...header.map(r => r.length));
    const cols = [];
    for (let c = 0; c < width; c++) {
      const parts = [];
      for (const r of header) { const x = r[c] || ''; if (x && parts[parts.length - 1] !== x) parts.push(x); }
      cols.push(parts);
    }
    const leaf = c => cols[c][cols[c].length - 1] || '', all = c => cols[c].join('>');
    const pick = f => cols.map((_, c) => c).filter(c => c > 0 && f(c));
    const parentGroup = c => cols[c].length > 1 && /지배|소유주/.test(cols[c][0]) && !/비지배/.test(cols[c][0]);
    const nci = pick(c => /비지배|소수주주/.test(all(c)));
    // '납입자본' 열은 자본금이 아니다(자본금 + 주식발행초과금)
    const capital = pick(c => /^(?:보통주|우선주)?자본금$/.test(leaf(c)));
    // 주식발행초과금이 들어가는 열(이 열이 따로 있으면 자본금·납입자본 열에는 주식발행초과금이 없다). '기타불입자본'은 회사마다 달라 넣지 않는다
    const surplus = pick(c => /^(?:자본잉여금|주식발행초과금|초과납입자본)$/.test(leaf(c)));
    const paidIn = pick(c => /^납입자본금?$/.test(leaf(c)));
    const parentSub = pick(c => !/비지배/.test(all(c)) && ((/^(?:소계|합계|계)$/.test(leaf(c)) && parentGroup(c)) ||
      (/지배|소유주/.test(leaf(c)) && ((cols[c].length === 1 && /(?:합계|소계|지분|귀속|귀속분|자본)$/.test(leaf(c))) || /(?:합계|소계|계)$/.test(leaf(c))))));
    const totals = pick(c => /총계$|^합계$|^총자본$|자본합계$|자본총계$|^계$|^총합계$/.test(leaf(c)) && !/지배|비지배|소계/.test(leaf(c)) && !parentGroup(c));
    return {cols: cols.map(p => p.join('>')), width, capital, surplus, paidIn, nci, parentSub, total: totals.length ? totals[totals.length - 1] : -1, rows};
  }
  const seDate = text => { const m = String(text || '').match(/(\d{4})\s*[.\-년]\s*(\d{1,2})\s*[.\-월]\s*(\d{1,2})/); return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null; };
  /** 기말 잔액 줄: '당기말'·'전기말' 표기를 먼저 보고, 없으면 날짜(가장 늦은 날짜 = 당기말, 그 1년 전 같은 날 = 전기말). */
  function equityEnds(eq) {
    const balance = eq.rows.filter(r => { const n = seText(r.label);
      return /기초|기말|^\d{2,4}[.\-년]\d{1,2}[.\-월]\d{1,2}|^\(?(?:전|당)기(?:초|말)|^(?:전|당)기[초말]/.test(n) && /기초|기말|\d{1,2}[.\-월]\d{1,2}|기[초말]/.test(n) && r.vals.slice(1).some(seNumeric); });
    const tagged = word => balance.filter(r => new RegExp(word + '\\s*말').test(String(r.label).replace(/\s+/g, '')));
    let current = tagged('당기').pop() || null, prior = tagged('전기').pop() || null;
    const dated = balance.map(r => ({r, d: seDate(r.label)})).filter(x => x.d);
    if (!current && dated.length) {
      const last = dated.reduce((a, b) => (b.d[0] * 10000 + b.d[1] * 100 + b.d[2] > a.d[0] * 10000 + a.d[1] * 100 + a.d[2] ? b : a));
      current = last.r;
    }
    if (!prior && current) {
      const d = seDate(current.label);
      const before = d && dated.filter(x => x.d[0] === d[0] - 1 && x.d[1] === d[1] && x.d[2] === d[2]).pop();
      if (before) prior = before.r;
    }
    return {current, prior};
  }
  const equityNetRows = eq => eq.rows.filter(r => /^(?:연결)?(?:당기|분기|반기)?순(?:이익|손실|손익)/.test(label(r.label)) && !/귀속|주당|포괄/.test(label(r.label)));
  /** 재무상태표에 '자본금' 행이 없고 '납입자본'만 있을 때, 자본변동표 '자본금' 열의 기말 값을 자본금으로 쓴다(예: 현대바이오, 텔레칩스).
   *  검산: 같은 기말 줄의 합계 열 = 재무상태표 자본총계(열 정렬 확인), 자본금 < 납입자본. 맞지 않는 기간은 unresolvedColumns. */
  function capitalFromEquity(eq, rows, number, substitute) {
    if (!eq || eq.total < 0) return null;
    // '자본금' 열이 있으면 그 열, 없으면 자본잉여금(초과납입자본) 열이 따로 있을 때만 '납입자본' 열을 확인용으로 쓴다(예: 에이테크솔루션)
    const strict = eq.capital.length > 0;
    const capCols = strict ? eq.capital : (eq.surplus.length ? eq.paidIn : []);
    if (!capCols.length) return null;
    const {current, prior} = equityEnds(eq);
    if (!current) return null;
    const num = v => { const x = number(numericText(v), true); return x === null ? null : Number(x); };
    const capitalOf = r => { let s = 0, any = false; for (const c of capCols) { const v = num(r.vals[c]); if (v !== null) { s += v; any = true; } } return any ? s : null; };
    const equity = resolve('자본총계', rows, [], [], number);
    if (!equity || equity.ambiguous) return null;
    const ends = {current, prior};
    const ok = col => {
      const r = ends[col]; if (!r) return false;
      const cap = capitalOf(r), total = num(r.vals[eq.total]), bs = num(equity[col]), sub = num(substitute[col]);
      return cap !== null && total !== null && bs !== null && Math.abs(total - bs) <= 2 && (sub === null || cap < sub - 2);
    };
    if (!strict || !ok('current')) {
      // 자본금 열 값이 납입자본과 같고 자본잉여금(주식발행초과금) 열이 따로 있으면, 납입자본에는 주식발행초과금이 없다 → 납입자본 = 자본금(예: 한빛소프트)
      if (!eq.surplus.length) return null;
      const same = col => { const r = ends[col]; if (!r) return false;
        const cap = capitalOf(r), total = num(r.vals[eq.total]), bs = num(equity[col]), sub = num(substitute[col]);
        return cap !== null && sub !== null && total !== null && bs !== null && Math.abs(total - bs) <= 2 && Math.abs(cap - sub) <= 2; };
      if (!same('current')) return null;
      const capName = eq.cols[capCols[0]].split('>').pop();
      return {...substitute, reason: `자본변동표에 '${capName}'과 '${eq.cols[eq.surplus[0]].split('>').pop()}' 열이 따로 있고 '${capName}' 열 기말 값 = ${String(substitute.label).trim()} → ${String(substitute.label).trim()} = 자본금`,
        unresolvedColumns: same('prior') ? [] : ['prior'], columnReason: '자본변동표에서 이 기간 기말 자본금을 확인하지 못했습니다.'};
    }
    const good = ['current', 'prior'].filter(ok);
    const text = r => eq.capital.length === 1 ? String(r.vals[eq.capital[0]]) : String(capitalOf(r));
    return {label: "자본금(자본변동표 '" + eq.cols[eq.capital[0]].split('>').pop() + "' 열)", current: text(current), prior: good.includes('prior') ? text(prior) : null,
      unit: substitute.unit, statementKey: substitute.statementKey, stmt: 'SE', pos: current.pos, priorPos: prior?.pos || null, colIndex: eq.capital[0],
      rowLabel: current.label, priorRowLabel: prior?.label || null, ambiguous: false, count: 1,
      reason: `재무상태표에 자본금 행 없음('${substitute.label}'은 자본금 + 주식발행초과금) · 자본변동표 '자본금' 열의 기말 값(검산: 같은 줄 합계 = 재무상태표 자본총계)`,
      unresolvedColumns: good.includes('prior') ? [] : ['prior'],
      columnReason: '자본변동표에서 이 기간 기말 자본금을 확인하지 못했습니다.'};
  }
  /** 손익계산서에서 당기순이익의 지배 몫을 끝내 찾지 못했을 때, 자본변동표 '당기순이익' 줄의 지배 소계 열 값을 쓴다(예: 싸이맥스, 더본코리아).
   *  검산: 그 줄의 합계 = 손익계산서 당기순이익, 지배 소계 + 비지배 = 합계. 당기순이익 줄은 전기·당기 두 줄(위가 전기). */
  function parentFromEquity(rows, number, netAliases, eq) {
    if (!eq || !eq.parentSub.length || eq.total < 0) return null;
    const ni = equityNetRows(eq);
    if (ni.length !== 2) return null;
    const net = resolve(NET, rows, netAliases || [], [], number);
    if (!net || net.ambiguous || net.unresolved) return null;
    const num = v => { const x = number(numericText(v), true); return x === null ? null : Number(x); };
    const ps = eq.parentSub[0], byCol = {prior: ni[0], current: ni[1]};
    const ok = col => {
      const r = byCol[col], t = num(r.vals[eq.total]), p = num(r.vals[ps]), v = num(net[col]);
      const n = eq.nci.reduce((a, c) => a + (num(r.vals[c]) || 0), 0);
      return t !== null && p !== null && v !== null && Math.abs(t - v) <= 2 && Math.abs(p + n - t) <= 2;
    };
    if (!ok('current')) return null;
    const good = ['current', 'prior'].filter(ok);
    return {label: '지배기업 소유주지분(자본변동표 당기순이익 줄)', current: String(ni[1].vals[ps]), prior: good.includes('prior') ? String(ni[0].vals[ps]) : null,
      unit: net.unit, statementKey: net.statementKey, stmt: 'SE', pos: ni[1].pos, priorPos: ni[0].pos, colIndex: ps, rowLabel: ni[1].label, priorRowLabel: ni[0].label,
      ambiguous: false, count: 1,
      reason: '손익계산서에 당기순이익의 지배 몫 없음 · 자본변동표 당기순이익 줄의 지배 소계(검산: 합계 = 손익계산서 당기순이익, 지배 + 비지배 = 합계)',
      unresolvedColumns: good.includes('prior') ? [] : ['prior'], columnReason: '자본변동표에서 이 기간 지배 몫의 검산이 맞지 않습니다.'};
  }
  /** 손익계산서에 귀속 구분이 없고 재무상태표에 비지배지분이 있을 때, 자본변동표의 '당기순이익' 행에서
   *  비지배지분 열이 0(또는 '-')이고 합계 열이 당기순이익과 같으면 그 해 당기순이익 전액이 지배기업 몫이다(예: 레이저쎌).
   *  자본변동표의 당기순이익 행은 전기·당기 두 줄(위가 전기)이어야 한다. 근거가 없는 열은 unresolvedColumns로 남긴다. */
  function zeroNciByEquityChanges(rows, number, netAliases, eq) {
    if (!eq || !eq.nci.length || eq.total < 0 || eq.total <= Math.max(...eq.nci)) return null;
    const ni = equityNetRows(eq);
    if (ni.length !== 2) return null;
    const net = resolve(NET, rows, netAliases || [], [], number);
    if (!net || net.ambiguous || net.unresolved) return null;
    const num = v => { const x = number(numericText(v), true); return x === null ? null : Number(x); };
    const isNci = rows.filter(r => nonControlling.test(label(r.label)));
    const byCol = {prior: ni[0], current: ni[1]};
    const ok = col => {
      const r = byCol[col], v = num(net[col]), t = num(r.vals[eq.total]);
      const n = eq.nci.reduce((a, c) => a + Math.abs(num(r.vals[c]) || 0), 0);
      return v !== null && t !== null && Math.abs(t - v) <= 2 && !n && isNci.every(x => !num(x[col]));
    };
    const good = ['current', 'prior'].filter(ok);
    if (!good.length) return null;
    return {...net, reason: '손익계산서에 귀속 구분 없음 · 자본변동표 당기순이익 행의 비지배지분 열 = 0 · 지배주주 순이익 = 당기순이익',
      equitySource: good.map(col => byCol[col].label),
      unresolvedColumns: ['current', 'prior'].filter(c => !good.includes(c)),
      columnReason: '감사보고서에서 대응 항목을 찾지 못했습니다. 이 기간은 자본변동표에서 비지배지분 몫이 0임을 확인하지 못했습니다.'};
  }
  function parentFromComprehensive(rows, number, valued, netAliases) {
    let own = [], nciRow = [];
    const start = rows.findIndex(r => { const n = label(r.label); return /포괄/.test(n) && ownerHeader.test(n) && !valued(r); });
    if (start >= 0) {
      const section = [];
      for (let i = start + 1; i < rows.length; i++) {
        const r = rows[i], n = label(r.label);
        if (!valued(r) || /주당|귀속|배분/.test(n) && !parent.test(n) && !nonControlling.test(n)) { if (section.length) break; continue; }
        section.push(r);
      }
      own = section.filter(r => parent.test(label(r.label)) && !nonControlling.test(label(r.label)));
      nciRow = section.filter(r => nonControlling.test(label(r.label)));
      if (section.length !== own.length + nciRow.length) return null;
    } else {
      const named = rows.filter(r => valued(r) && /포괄/.test(label(r.label)) && !/기타포괄/.test(label(r.label)));
      own = named.filter(r => parent.test(label(r.label)) && !nonControlling.test(label(r.label)));
      nciRow = named.filter(r => nonControlling.test(label(r.label)));
    }
    if (own.length !== 1 || nciRow.length > 1) return null;
    // '당기총포괄순이익'처럼 '순'이 들어간 표기도 총포괄손익 합계로 본다
    const totals = rows.filter(r => { const n = label(r.label); return /^(?!기타)[가-힣]*총포괄순?(?:손익|이익|손실)/.test(n) && !ownerHeader.test(n) && !parent.test(n) && !nonControlling.test(n) && valued(r); });
    if (totals.length !== 1) return null;
    const total = totals[0];
    const net = resolve(NET, rows, netAliases || [], [], number);
    if (!net || net.ambiguous || net.unresolved) return null;
    const num = (r, col) => number(numericText(r[col]), true);
    const near = (a, b) => a !== null && b !== null && Math.abs(Number(a) - Number(b)) <= 2;
    const ok = col => {
      const n = num(net, col), c = num(total, col), p = num(own[0], col);
      if (!near(n, c) || p === null || Number(p) === 0) return false;
      if (!nciRow.length) return near(p, c);
      const o = num(nciRow[0], col);
      return o !== null && near(String(Number(p) + Number(o)), c);
    };
    const good = ['current', 'prior'].filter(ok);
    if (!good.length) return null;
    return {...own[0], reason: '기타포괄손익 없음(당기순이익 = 총포괄손익) · 총포괄손익의 지배기업 몫 = 지배주주 순이익' + (nciRow.length ? ' · 검산(지배 + 비지배 = 총포괄손익) 일치' : ''),
      ambiguous: false, count: 1,
      unresolvedColumns: ['current', 'prior'].filter(c => !good.includes(c)),
      columnReason: '감사보고서에서 대응 항목을 찾지 못했습니다. 이 기간은 기타포괄손익이 있어 총포괄손익의 지배 몫을 지배주주 순이익으로 볼 수 없습니다.'};
  }
  function splitParent(rows, number, valued) {
    let inNet = false, inComprehensive = false;
    const candidates = [];
    rows.forEach((row, i) => {
      const n = label(row.label);
      if ((netRule.test(n) && !netExclude.test(n) && !parent.test(n)) || netHeader.test(n)) { inNet = true; inComprehensive = false; return; }
      if (comprehensiveTotal.test(n) || (/포괄/.test(n) && ownerHeader.test(n))) { inComprehensive = true; return; }
      if (inNet && !inComprehensive) candidates.push({row, i, n});
    });
    const isPart = (n, kind) => new RegExp('^' + kind + '(?:영업|사업)').test(n);
    let parts = null, head = null;
    for (const c of candidates) {
      // '지배회사 소유주지분에 대한 주당이익' 같은 주당이익 머리줄과 그 아래 주당 금액은 지배 몫이 아니다
      if (!parent.test(c.n) || nonControlling.test(c.n) || valued(c.row) || /주당/.test(c.n)) continue;
      const next = rows.slice(c.i + 1, c.i + 3).filter(x => valued(x) && !/주당/.test(label(x.label)));
      const cont = next.find(x => isPart(label(x.label), '계속')), disc = next.find(x => isPart(label(x.label), '중단'));
      if (cont && disc) { parts = [cont, disc]; head = c.row; break; }
    }
    if (!parts) {
      const own = candidates.filter(c => parent.test(c.n) && !nonControlling.test(c.n) && valued(c.row) && !notAttribution.test(c.n));
      const cont = own.filter(c => /계속/.test(c.n)), disc = own.filter(c => /중단/.test(c.n));
      if (cont.length === 1 && disc.length === 1) parts = [cont[0].row, disc[0].row];
    }
    let partNci = null;
    // '지배기업의 소유주에 귀속될 계속영업당기순이익'처럼 이름에 계속·중단이 붙은 두 줄이 당기순이익 행보다 위에 있는 서식(예: 솔브레인홀딩스).
    // 총포괄손익 앞의 행만 보고, 같은 위치의 비지배 두 줄로 검산한다.
    if (!parts) {
      // 표 제목 '연결포괄손익계산서' 같은 금액 없는 줄은 총포괄손익 시작이 아니다
      const ciStart = rows.findIndex(r => { const n = label(r.label); return (comprehensiveTotal.test(n) && valued(r) && !/계산서$/.test(n)) || (/포괄/.test(n) && ownerHeader.test(n)); });
      const pool = (ciStart >= 0 ? rows.slice(0, ciStart) : rows).filter(r => valued(r) && !notAttribution.test(label(r.label)));
      const own = pool.filter(r => parent.test(label(r.label)) && !nonControlling.test(label(r.label)) && !perShare.test(label(r.label)));
      const cont = own.filter(r => /계속/.test(label(r.label))), disc = own.filter(r => /중단/.test(label(r.label)));
      if (cont.length === 1 && disc.length === 1 && own.length === 2) {
        parts = [cont[0], disc[0]];
        partNci = pool.filter(r => nonControlling.test(label(r.label)) && /계속|중단/.test(label(r.label)));
      }
    }
    // 계속영업이익의 귀속 / 중단영업이익의 귀속이 각각 따로 있는 서식: 구간별 지배 행을 하나씩 찾는다
    if (!parts) {
      const sections = {계속: [], 중단: []};
      let kind = null;
      rows.forEach(row => {
        const n = label(row.label);
        const m = n.match(/^(계속|중단)(?:영업|사업)(?:당기|분기|반기)?순?(?:이익|손익|손실)+.*(?:귀속|배분)$/);
        if (m) { kind = m[1]; return; }
        if (!valued(row) || /귀속|배분|주당/.test(n)) { if (!valued(row) || /귀속|배분/.test(n)) kind = null; return; }
        if (kind) sections[kind].push(row);
      });
      const own = list => list.filter(r => parent.test(label(r.label)) && !nonControlling.test(label(r.label)));
      const cont = own(sections.계속), disc = own(sections.중단);
      if (cont.length === 1 && disc.length === 1) {
        parts = [cont[0], disc[0]];
        partNci = [...sections.계속, ...sections.중단].filter(r => nonControlling.test(label(r.label)));
      }
    }
    if (!parts) return null;
    let signed = true;
    const val = (r, col) => signed ? signedAmount(PARENT_NET, r.label, r[col], number) : number(numericText(r[col]), true);
    const sum = (list, col) => list.reduce((acc, r) => {
      const v = val(r, col);
      return acc === null || v === null ? null : String(Number(acc) + Number(v));
    }, '0');
    const add = col => {
      const [a, b] = parts.map(r => val(r, col));
      if (a === null || b === null) return null;
      return subtract(a, b.startsWith('-') ? b.slice(1) : b === '0' ? '0' : '-' + b, number);
    };
    // 검산: 지배(계속+중단) + 비지배 = 당기순이익 (재무제표 안의 금액끼리, 표시 단위 ±2)
    const net = resolve(NET, rows, [], [], number);
    if (!net || net.ambiguous || net.unresolved) return null;
    const nci = [];
    for (const c of candidates) {
      if (!nonControlling.test(c.n)) continue;
      if (valued(c.row)) { nci.push(c.row); continue; }
      rows.slice(c.i + 1, c.i + 3).filter(x => valued(x) && /^(?:계속|중단)(?:영업|사업)/.test(label(x.label))).forEach(x => nci.push(x));
    }
    const nciRows = partNci || (nci.some(r => /계속|중단/.test(label(r.label))) ? nci.filter(r => /계속|중단/.test(label(r.label))) : nci.slice(0, 1));
    const passes = () => {
      const checks = ['current', 'prior'].map(col => {
        const p = add(col), n = number(numericText(net[col]), true), o = nciRows.length ? sum(nciRows, col) : '0';
        if (p === null || n === null || o === null) return null;
        return Math.abs(Number(p) + Number(o) - Number(n)) <= 2;
      }).filter(x => x !== null);
      return checks.length && checks.every(Boolean);
    };
    if (!passes()) { signed = false; if (!passes()) return null; }
    return {...parts[0], label: (head ? head.label : '지배기업 소유주지분') + ' (계속영업 + 중단영업 합산)',
      current: add('current'), prior: add('prior'), ambiguous: false, count: 1, secondRow: parts[1],
      reason: partNci ? '계속영업이익 귀속의 지배 몫 + 중단영업이익 귀속의 지배 몫 합산 · 검산(지배 + 비지배 = 당기순이익) 일치'
        : `계속영업(${parts[0].label}) + 중단영업(${parts[1].label}) 합산 · 검산(지배 + 비지배 = 당기순이익) 일치`};
  }
  /* ── 금액 계산으로 손익 방향 정하기 ─────────────────────────────────
   * 계정명('영업손실' 등)보다 표 안의 계산을 먼저 본다. 계산이 맞아떨어질 때만 그 방향을 쓰고, 아니면 계정명 규칙을 쓴다.
   *   영업손익 = 매출총이익 − 판매비와관리비 · 세전손익 = 영업손익 ± 영업외 항목 · 당기순손익 = 세전손익 − 법인세(± 중단영업)
   *   지배 몫: 당기순손익과 금액이 같으면 당기순손익의 방향
   * 2023~2026년 전수: 영업손익 24,328칸 중 계정명과 어긋난 8칸이 모두 원문 표기 오류였다
   * (셀피글로벌·청보·파루 '영업손실'인데 이익, 한주에이알티 괄호 누락, 서원인텍 '영업손실(이익)').
   * 손실을 양수·이익을 괄호로 적는 반대 관례(제이씨현시스템)도 계산으로 바로잡힌다. */
  const GP_ROW = /^매출총(?:이익|손실|손익)(?:손실|이익)?$/;
  const SGA_ROW = /^판매비(?:와|및)?(?:일반)?관리비$|^판매관리비$/;
  const REV_ROW = /^(?:매출액|매출|수익|매출액수익)$/;
  const COGS_ROW = /^매출원가$/;
  const OPREV_ROW = /^영업수익$/;
  const OPEX_ROW = /^영업비용$/;
  const OP_ROW = /^(?:연결)?영업(?:이익|손실|손익)(?:이익|손실)?$/;
  const PT_ROW = /^(?:법인세비용차감전|법인세차감전)(?:계속영업|계속사업)?(?:순)?(?:이익|손실|손익)(?:이익|손실)?$/;
  const TAX_ROW = /^(?:계속영업)?법인세(?:비용|수익|이익|효과)(?:수익|이익|비용)?$/;
  const NI_ROW = /^(?:연결)?(?:당기)?(?:연결)?순(?:이익|손실|손익)(?:이익|손실)?$|^(?:연결)?당기순(?:이익|손실|손익)(?:이익|손실)?$/;
  const OTHER_SUBTOTAL = /^영업외(?:손익|수익|비용)$|^기타(?:영업외)?손익$|^금융손익$/;
  const TOP_NUMBER = /^\s*[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫIVXL]+\s*[.．]/;
  const DETAIL_NUMBER = /^\s*(?:\d+|[가-하])\s*[.．)]/;
  function arithmeticSigns(rows, number) {
    const v = (r, col) => { const t = number(numericText(r?.[col]), true); return t === null ? null : Number(t); };
    const names = rows.map(r => label(r.label));
    const valuedRow = i => ['current', 'prior'].some(col => v(rows[i], col) !== null);
    const find = (re, from, to) => { for (let i = Math.max(0, from); i < Math.min(rows.length, to); i++) if (re.test(names[i]) && valuedRow(i)) return i; return -1; };
    const lossName = name => /손실|비용|원가|손상/.test(name) && !/수익|이익|환입/.test(name);
    const gainName = name => /수익|이익|환입/.test(name) && !/손실|비용|원가|손상/.test(name);
    // 더하고 빼는 항목: 이름이 수익·이익이면 더하고, 비용·손실이면 뺀다(괄호로 적은 비용도 뺀다). 이름이 '○○손익'이면 표시된 부호대로
    const term = (name, x) => gainName(name) ? Math.abs(x) : lossName(name) ? -Math.abs(x) : x;
    const close = (a, b, tol) => Math.abs(Math.abs(a) - Math.abs(b)) <= tol;
    // 영업손익 계산식: 매출총이익 − 판관비 → 매출액 − 매출원가 − 판관비 → 영업수익 − 영업비용
    const g = find(GP_ROW, 0, rows.length);
    let o = -1, opParts = null;
    if (g >= 0) {
      const sg = find(SGA_ROW, g + 1, g + 8);
      if (sg >= 0) { o = find(OP_ROW, sg + 1, sg + 30); opParts = col => { const gp = v(rows[g], col), sga = v(rows[sg], col);
        return gp === null || sga === null ? null : (gp > 0 && lossName(names[g]) ? -gp : gp) - Math.abs(sga); }; }
    }
    if (o < 0) {
      const rv = find(REV_ROW, 0, rows.length), cg = rv >= 0 ? find(COGS_ROW, rv + 1, rv + 4) : -1, sg = cg >= 0 ? find(SGA_ROW, cg + 1, cg + 6) : -1;
      if (sg >= 0) { o = find(OP_ROW, sg + 1, sg + 30); opParts = col => { const a = v(rows[rv], col), b = v(rows[cg], col), c = v(rows[sg], col);
        return a === null || b === null || c === null ? null : Math.abs(a) - Math.abs(b) - Math.abs(c); }; }
    }
    if (o < 0) {
      const ov = find(OPREV_ROW, 0, rows.length), ox = ov >= 0 ? find(OPEX_ROW, ov + 1, ov + 6) : -1;
      if (ox >= 0) { o = find(OP_ROW, ox + 1, ox + 30); opParts = col => { const a = v(rows[ov], col), b = v(rows[ox], col);
        return a === null || b === null ? null : Math.abs(a) - Math.abs(b); }; }
    }
    if (o < 0) return null;
    const p = find(PT_ROW, o + 1, o + 60);
    const t = p >= 0 ? find(TAX_ROW, p + 1, p + 4) : -1;
    const n = t >= 0 ? find(NI_ROW, t + 1, t + 5) : -1;
    const out = {op: {}, pt: {}, ni: {}, rows: {op: rows[o], pt: p >= 0 ? rows[p] : null, ni: n >= 0 ? rows[n] : null}};
    for (const col of ['current', 'prior']) {
      const op = v(rows[o], col), opCalc = opParts(col);
      if (!op || opCalc === null || !opCalc || !close(opCalc, op, 2)) continue;
      out.op[col] = Math.sign(opCalc);
      const pt = p >= 0 ? v(rows[p], col) : null;
      if (!pt) continue;
      // 영업외 항목: 전체, 소계 줄 빼고, 소계 줄만 — 세 가지 중 맞아떨어지는 계산을 쓴다
      // 소계 줄과 세부 줄이 함께 있는 서식: 이름(영업외손익 등)이나 번호(로마숫자 = 상위 줄, '1.' = 세부 줄)로 한쪽만 더해 본다
      const between = [];
      for (let i = o + 1; i < p; i++) {
        const x = v(rows[i], col); if (!x) continue;
        const raw = String(rows[i].label ?? '');
        between.push({sub: OTHER_SUBTOTAL.test(names[i]), top: TOP_NUMBER.test(raw), detail: DETAIL_NUMBER.test(raw), value: term(names[i], x)});
      }
      const lists = [between];
      if (between.some(x => x.sub)) lists.push(between.filter(x => !x.sub), between.filter(x => x.sub));
      if (between.some(x => x.top) && between.some(x => !x.top)) lists.push(between.filter(x => x.top));
      if (between.some(x => x.detail) && between.some(x => !x.detail)) lists.push(between.filter(x => !x.detail));
      const sums = lists.map(list => ({total: list.reduce((acc, x) => acc + x.value, 0), terms: list.length}));
      const hit = sums.find(({total, terms}) => opCalc + total && close(opCalc + total, pt, 2 + terms));
      if (!hit) continue;
      const ptCalc = opCalc + hit.total;
      out.pt[col] = Math.sign(ptCalc);
      const tax = t >= 0 ? v(rows[t], col) : null, ni = n >= 0 ? v(rows[n], col) : null;
      if (tax === null || !ni) continue;
      // 법인세: '법인세비용'은 양수면 차감(괄호면 환급), '법인세수익'은 더함
      let niCalc = ptCalc - (gainName(names[t]) ? -Math.abs(tax) : tax);
      for (let i = t + 1; i < n; i++) { const x = v(rows[i], col); if (x && /중단/.test(names[i])) niCalc += term(names[i], x); }
      if (niCalc && close(niCalc, ni, 2)) out.ni[col] = Math.sign(niCalc);
    }
    return out;
  }
  const SIGN_KEY = {[OPERATING]: 'op', [PRETAX]: 'pt', [NET]: 'ni'};
  const SIGN_BASIS = {op: '매출총이익 − 판매비와관리비 등', pt: '영업손익 ± 영업외 항목', ni: '법인세비용차감전손익 − 법인세'};
  // 계산으로 방향이 확인된 줄을 보고 이 표가 쓰는 부호 관례를 정한다.
  //   literal: 표시된 부호 그대로(이익은 양수, 손실은 괄호)  ·  reverse: '손실' 이름 줄은 손실을 양수, 이익을 괄호로 적음
  // 계산 근거가 없는 줄에는 같은 표의 관례를 쓴다(셀피글로벌 세전·당기순손익, 제이씨현시스템 지배 몫).
  function statementConvention(a, field, number) {
    const known = [];
    for (const key of ['op', 'pt', 'ni']) for (const col of Object.keys(a[key])) {
      const row = a.rows[key], raw = number(numericText(row?.[col]), true);
      if (raw === null || Number(raw) === 0) continue;
      const lossLabel = /손실/.test(label(row.label)) && !/이익|손익/.test(label(row.label));
      known.push({sign: a[key][col], raw: Math.sign(Number(raw)), lossLabel,
        byName: (s => s === null || Number(s) === 0 ? 0 : (s.startsWith('-') ? -1 : 1))(signedAmount(field, row.label, row[col], number))});
    }
    if (!known.length) return null;
    const fits = f => known.every(k => f(k) === k.sign);
    const literal = fits(k => k.raw), reverse = fits(k => k.lossLabel ? -k.raw : k.raw), byName = fits(k => k.byName);
    if (byName) return null;                       // 계정명 규칙과 맞으면 바꿀 것이 없다
    if (literal && !reverse) return 'literal';
    if (reverse && !literal) return 'reverse';
    return null;
  }
  function withArithmeticSign(field, r, rows, number) {
    if (!r || r.ambiguous || r.unresolved || r.exception || !signedFields.has(field) || !Array.isArray(rows) || !rows.length) return r;
    const a = arithmeticSigns(rows, number);
    if (!a) return r;
    // 같은 줄인지: 위치(ti·ri 또는 row)가 같거나, 정규화한 이름과 당기·전기 금액의 크기가 같으면 같은 줄로 본다
    // (손실 구간 규칙이 부호를 바꾼 값, 포괄손익계산서에 반복된 같은 금액의 줄도 같은 줄로 본다)
    const mag = (x, col) => { const t = number(numericText(x?.[col]), true); return t === null ? null : Math.abs(Number(t)); };
    const same = (x, y) => !!x && !!y && (
      (x.ti !== undefined && x.ti === y.ti && x.ri === y.ri) ||
      (x.row !== undefined && x.row === y.row && (x.statementKey ?? null) === (y.statementKey ?? null)) ||
      (label(x.label) === label(y.label) && ['current', 'prior'].every(col => mag(x, col) === mag(y, col))));
    const signs = {}, basis = {};
    const key = SIGN_KEY[field];
    if (key && same(a.rows[key], r)) for (const col of Object.keys(a[key])) { signs[col] = a[key][col]; basis[col] = SIGN_BASIS[key]; }
    if (field === PARENT_NET && a.rows.ni) {
      for (const col of ['current', 'prior']) {
        const ni = number(numericText(a.rows.ni[col]), true), pv = number(numericText(r[col]), true);
        if (!a.ni[col] || ni === null || pv === null || Number(pv) === 0) continue;
        if (Math.abs(Math.abs(Number(pv)) - Math.abs(Number(ni))) <= 2) { signs[col] = a.ni[col]; basis[col] = '당기순손익과 같은 금액 · ' + SIGN_BASIS.ni; continue; }
        // 지배 몫 = 당기순손익 − 비지배 몫: 지배 줄 바로 뒤의 비지배 줄로, 비지배 부호를 두 가지로 놓고 금액이 맞는 쪽
        const at = rows.findIndex(x => same(x, r));
        const nciRow = at >= 0 ? rows.slice(at + 1, at + 4).find(x => nonControlling.test(label(x.label))) : null;
        const nci = nciRow ? number(numericText(nciRow[col]), true) : null;
        if (nci === null || Number(nci) === 0) continue;
        const niSigned = a.ni[col] * Math.abs(Number(ni));
        const fits = [1, -1].map(sg => niSigned - sg * Math.abs(Number(nci))).filter(calc => calc && Math.abs(Math.abs(calc) - Math.abs(Number(pv))) <= 2);
        if (fits.length === 1) { signs[col] = Math.sign(fits[0]); basis[col] = '당기순손익 − 비지배 몫'; }
      }
    }
    // 손실 구간 규칙(lossSectionSign)이 이미 부호를 반영한 값은 다시 뒤집지 않는다
    const convention = /부호를 반영/.test(r.reason || '') ? null : statementConvention(a, field, number);
    if (convention) {
      // 지배 몫 줄은 당기순손익 줄의 관례를 따른다(제이씨현시스템: '당기순손실' 귀속 아래 '지배기업소유주지분')
      const named = field === PARENT_NET && a.rows.ni ? a.rows.ni : r;
      const lossLabel = /손실/.test(label(named.label)) && !/이익|손익/.test(label(named.label));
      for (const col of ['current', 'prior']) {
        if (signs[col]) continue;
        const raw = number(numericText(r[col]), true);
        if (raw === null || Number(raw) === 0) continue;
        const rawSign = Math.sign(Number(raw));
        signs[col] = convention === 'reverse' && lossLabel ? -rawSign : rawSign;
        basis[col] = convention === 'literal' ? '같은 표의 다른 손익 줄이 계산상 표시된 부호대로임' : "같은 표가 '손실' 줄에 손실을 양수·이익을 괄호로 적음";
      }
    }
    if (!Object.keys(signs).length) return r;
    const notes = {};
    for (const col of Object.keys(signs)) {
      const byName = signedAmount(field, r.label, r[col], number);
      const nameSign = byName === null || Number(byName) === 0 ? 0 : (byName.startsWith('-') ? -1 : 1);
      if (nameSign && nameSign !== signs[col]) {
        notes[col] = `원문 계정명('${String(r.label).trim()}')과 달리 ${signs[col] > 0 ? '이익' : '손실'}으로 보고 비교했습니다(근거: ${basis[col]}).`;
      }
    }
    return {...r, signHint: signs, signNote: notes};
  }
  function resolveSigned(field, rows, base = [], custom = [], number, context = {}) {
    return withArithmeticSign(field, resolve(field, rows, base, custom, number, context), rows, number);
  }

  /** 자산총계 = 부채총계 + 자본총계 (표시 단위 기준 ±2 허용). 셋 다 확정된 경우에만 판단한다. */
  function balanceCheck(assets, liabilities, equity, number) {
    const ok = r => r && !r.ambiguous && !r.unresolved && !r.exception;
    if (![assets, liabilities, equity].every(ok)) return null;
    const res = [];
    for (const col of ['current', 'prior']) {
      const a = number(numericText(assets[col]), true), l = number(numericText(liabilities[col]), true), e = number(numericText(equity[col]), true);
      if (a === null || l === null || e === null) continue;
      res.push(Math.abs(Number(a) - Number(l) - Number(e)) <= 2);
    }
    return res.length ? res.every(Boolean) : null;
  }
  /** 검산이 맞지 않는 열의 금액과 차이를 사람이 읽을 문장으로 만든다(표시 단위 그대로) */
  /** 검산이 맞지 않는 열(current/prior) 목록 */
  function balanceFailedColumns(assets, liabilities, equity, number) {
    return ['current', 'prior'].filter(col => {
      const a = number(numericText(assets?.[col]), true), l = number(numericText(liabilities?.[col]), true), e = number(numericText(equity?.[col]), true);
      return a !== null && l !== null && e !== null && Math.abs(Number(a) - Number(l) - Number(e)) > 2;
    });
  }
  function balanceDetail(assets, liabilities, equity, number) {
    const fmt = v => String(v).replace(/^(-?)(\d+)/, (m, s, d) => s + d.replace(/\B(?=(\d{3})+(?!\d))/g, ','));
    const parts = [];
    for (const [col, name] of [['current', '당기'], ['prior', '전기']]) {
      const a = number(numericText(assets?.[col]), true), l = number(numericText(liabilities?.[col]), true), e = number(numericText(equity?.[col]), true);
      if (a === null || l === null || e === null) continue;
      const sum = Number(l) + Number(e), diff = Number(a) - sum;
      if (Math.abs(diff) > 2) parts.push(`${name} 자산총계 ${fmt(a)} ≠ 부채총계+자본총계 ${fmt(sum)} (차이 ${fmt(diff)})`);
    }
    return parts.join(', ');
  }
  function subtract(a, b, number) {
    const left = number(numericText(a), true), right = number(numericText(b), true);
    if (left === null || right === null) return null;
    const places = Math.max((left.split('.')[1] || '').length, (right.split('.')[1] || '').length);
    const scaled = n => BigInt(n.replace('-', '').replace('.', '') + '0'.repeat(places - (n.split('.')[1] || '').length)) * (n.startsWith('-') ? -1n : 1n);
    const value = scaled(left) - scaled(right);
    const text = String(value < 0n ? -value : value).padStart(places + 1, '0');
    return (value < 0n ? '-' : '') + (places ? text.slice(0, -places) + '.' + text.slice(-places) : text);
  }

  /* ── 재무제표 제목과 구간 ─────────────────────────────────────── */
  const statementPattern = /^(?:첨부|요약|연결|별도|개별|분리|포괄)*(재무상태표|대차대조표|포괄손익계산서|손익계산서|자본변동표|현금흐름표|이익잉여금처분계산서|결손금처리계산서|이익잉여금처분계산서안|결손금처리계산서안)/;
  function statementKey(text, strict = true) {
    // 이전 표의 말미 문구와 다음 표 제목이 한 문단이나 엑셀 셀로 붙는 서식이 있다.
    const n = label(text).replace(/^별첨주석참조[.。]?/, ''), m = n.match(statementPattern);
    if (!m) return null;
    const rest = n.slice(m[0].length);
    if (strict && rest.length > 40 && !/^(?:계속|20\d{2}|제\d+|단위|당기|전기|\d{4})/.test(rest)) return null;
    return /재무상태표|대차대조표/.test(m[1]) ? 'BS' : /손익계산서/.test(m[1]) ? 'IS' :
      m[1] === '자본변동표' ? 'SE' : m[1] === '현금흐름표' ? 'CF' : 'X';
  }
  function isNoteTitle(text) {
    return /^(?:연결|별도|개별)?(?:재무제표)?(?:에대한)?주석$|^주석\d*$|^외부감사실시내용|^내부회계관리제도/.test(label(text));
  }

  /* ── 결산일과 과거 보고서 ─────────────────────────────────────── */
  function fiscalDates(lines) {
    const dates = new Set();
    for (const line of lines) {
      for (const m of String(line ?? '').matchAll(/(20\d{2}|19\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?:\s*일)?/g)) {
        const key = [m[1], m[2].padStart(2, '0'), m[3].padStart(2, '0')].join('-');
        const dt = new Date(key + 'T00:00:00Z');
        if (Number.isFinite(dt.getTime()) && dt.toISOString().slice(0, 10) === key && !/-01-01$/.test(key)) dates.add(key);
      }
    }
    return [...dates].sort().reverse().slice(0, 2);
  }
  const NO_PRIOR_PERIOD = '공시에 직전 결산기간이 없다고 표시되어 비교 대상에서 제외합니다.';
  function isPeriodPlaceholder(value) {
    const raw = String(value ?? '').trim();
    return !raw || /^[-–—]$/.test(raw) || /^0+(?:\.0+)?$/.test(raw);
  }
  function hasNoPriorPeriod(start, end, priorValues) {
    const dash = /^[-–—]$/;
    return dash.test(String(start ?? '').trim()) && dash.test(String(end ?? '').trim()) && priorValues.every(isPeriodPlaceholder);
  }
  function yearsBefore(date, years) {
    if (!date) return null;
    const y = Number(date.slice(0, 4)) - years, md = date.slice(4);
    if (md === '-02-29' && !((y % 4 === 0 && y % 100 !== 0) || y % 400 === 0)) return y + '-02-28';
    if (md === '-02-28' && ((y % 4 === 0 && y % 100 !== 0) || y % 400 === 0)) return y + '-02-29';
    return y + md;
  }
  /** 기준 보고서의 결산일에서 age 년 전 결산일. 직전 결산일이 표시돼 있으면 그 날짜를 우선한다. */
  function expectedClosing(dates, age, chain = []) {
    if (!age) return dates?.[0] || null;
    if (age === 1 && dates?.[1]) return dates[1];
    const previous = chain[age - 1];
    if (previous?.dates?.[1]) return previous.dates[1];
    return yearsBefore(dates?.[0], age);
  }
  /** 같은 범위·결산일의 보고서 중 하나를 고른다. 둘 이상이면 받은 순서상 마지막(제출 당시 최신본) */
  function pickReport(reports, scope, closing) {
    const options = (reports || []).filter(r => r.scope === scope && r.dates?.[0] === closing);
    return options.length ? options[options.length - 1] : null;
  }
  /** 보고서에서 읽은 결산일들(ends) 중 기대 결산일과 7일 이내인 것이 있으면 같은 기간으로 본다(52·53주 회계연도, 제목 연도 오기 대비). */
  function sameClosing(ends, expected) {
    if (!expected) return true;
    const e = Date.parse(expected + 'T00:00:00Z');
    return (ends || []).some(d => d && Math.abs(Date.parse(d + 'T00:00:00Z') - e) <= 7 * 86400000);
  }
  /** 직전 보고서는 원 단위인데 공시가 올해 보고서(천원·백만원) 단위로 반올림돼 기재된 경우: 올해 단위 1 이내 차이는 허용 */
  function withinCoarseUnit(draft, value, valueFactor, coarseFactor, number) {
    const d = number(numericText(draft), true), v = number(numericText(value), true);
    if (d === null || v === null || !(coarseFactor > valueFactor)) return false;
    return Math.abs(Number(d) - Number(v) * valueFactor) <= coarseFactor;
  }
  function companyIdentity(lines) {
    for (const line of lines) {
      const text = label(line).replace(/^(?:회사명|회사)/, '');
      const m = text.match(/^(?:주식회사|㈜)?([가-힣a-zA-Z0-9&]{2,}?)(?:주식회사|㈜)?(?:와|과)?(?:그)?(?:종속(?:기업|회사)들?)?$/);
      if (m && /주식회사|㈜/.test(text)) return m[1];
    }
    return '';
  }

  /* ── 단위서식 계산 ────────────────────────────────────────────── */
  function lossRate(loss, equity, number) {
    const l = number(numericText(loss), true), e = number(numericText(equity), true);
    if (l === null || e === null || Number(e) <= 0) return null;
    return Math.abs(Number(l)) / Number(e) * 100;
  }
  function isRefixingApplied(text) {
    const n = label(text);
    return /^(?:해당|예|Y|O|적용)$/i.test(n);
  }

  /* ── 과거 '감사보고서 제출' 공시 값(disclosure-history/disclosure-values.js) ──
   * 직전·과거 사업연도 공시값은 그 해 공시의 같은 서식 칸 당기 값과 대조한다. 계정 식별이 필요 없다.
   * 키: 상단은 '범위|계정'(sep·con, 띄어쓰기 제거), 하단은 아래 HISTORY_UNIT 의 공통 키. build_history.py 와 같아야 한다. */
  const HISTORY_UNIT = {
    '자본잠식률|자본잠식률(%)': 'unit|자본잠식률', 'unit|자본잠식률(%)': 'unit|자본잠식률',
    '자본잠식률|자기자본[비지배지분 제외]': 'unit|자기자본비지배제외', 'unit|자본총계[비지배지분 제외]': 'unit|자기자본비지배제외',
    '자본잠식률|자본금': 'unit|자본금', 'unit|자본금': 'unit|자본금',
    '3개년 손실률|법인세비용차감전계속사업손실': 'unit|세전손실',
    '3개년 손실률|자기자본[비지배지분 포함]': 'unit|자기자본비지배포함',
    '5개년 영업손실|영업손실': 'unit|영업손실'};
  const HISTORY_AGE = {'당해': 0, 'T': 0, '직전': 1, 'T-1': 1, 'T-2': 2, 'T-3': 3, 'T-4': 4};
  /** 서식 매핑 키('구분|항목|기간') → {key, age} */
  function historyKeyFor(mappingKey) {
    const parts = String(mappingKey || '').split('|');
    const age = HISTORY_AGE[parts.pop()];
    if (age === undefined) return null;
    const sectionItem = parts.join('|');
    if (HISTORY_UNIT[sectionItem]) return {key: HISTORY_UNIT[sectionItem], age};
    const scope = /^(?:sep|개별\/별도)$/.test(parts[0]) ? 'sep' : /^(?:con|연결)$/.test(parts[0]) ? 'con' : null;
    return scope && parts[1] ? {key: scope + '|' + parts[1].replace(/\s+/g, ''), age} : null;
  }
  const historyName = s => String(s || '').replace(/\s+|주식회사|\(주\)|㈜|\(株\)/g, '');
  function historyData() { return typeof window !== 'undefined' ? window.YOO_DISCLOSURE_VALUES || null : null; }
  /** 고유번호가 있으면 그것으로, 없으면 회사명(정확히 한 회사만 맞을 때)으로 찾는다 */
  function historyCorp(corp, names) {
    const data = historyData();
    if (!data) return null;
    if (corp && data.corps[corp]) return corp;
    const want = new Set((names || []).map(historyName).filter(n => n.length >= 2));
    if (!want.size) return null;
    const hits = Object.keys(data.corps).filter(id => data.corps[id].n.some(n => want.has(historyName(n))));
    return hits.length === 1 ? hits[0] : null;
  }
  /** age 년 전 공시를 직전 결산일 사슬로 찾아 그 공시의 key 칸 당기 값을 돌려준다 */
  function historyLookup(ctx, key, age) {
    const data = historyData();
    if (!data || !age || !key) return null;
    const id = historyCorp(ctx.corp, ctx.names);
    if (!id) return null;
    const ki = data.keys.indexOf(key);
    if (ki < 0) return null;
    // 기준일 이전 공시만 쓴다. 같은 날 낸 공시는 접수번호가 앞선 것만(예: 일월지엠엘 2021·2022년 결산 공시를 같은 날 제출)
    const list = data.corps[id].f.filter(f => !ctx.asOf || f[1] < ctx.asOf || (f[1] === ctx.asOf && ctx.asOfRcept && f[0] < ctx.asOfRcept));
    let end = ctx.priorEnd || (ctx.currentEnd ? yearsBefore(ctx.currentEnd, 1) : null), rec = null;
    for (let a = 1; a <= age; a++) {
      // 결산일을 알 수 없으면 바로 앞 공시를 직전 사업연도 공시로 본다
      if (!end) { if (a > 1 || !list.length) return null; rec = list[list.length - 1]; end = rec[3] || yearsBefore(rec[2], 1); continue; }
      const same = list.filter(f => sameClosing([f[2]], end));
      if (!same.length) return {missing: true, expected: end, corp: id};
      rec = same[same.length - 1];
      end = rec[3] || yearsBefore(rec[2], 1);
    }
    const value = rec[5][ki];
    const names = data.corps[id].n, pastName = names[rec[6] ?? names.length - 1] || '';
    const nowName = (ctx.names || [])[0] || names[data.corps[id].f[data.corps[id].f.length - 1][6] ?? names.length - 1] || '';
    // 합병 전 기업인수목적회사(스팩)가 낸 공시: 값이 같을 때만 근거로 쓰고, 다르면 판정에 쓰지 않는다
    const spac = /기업인수목적|스팩/.test(pastName.replace(/\s+/g, '')) && !/기업인수목적|스팩/.test(String(nowName).replace(/\s+/g, ''));
    return {rcept: rec[0], date: rec[1], end: rec[2], market: rec[4], value: value === undefined ? null : value, corp: id, name: pastName, spac};
  }
  /** 공시값끼리 비교: '-'·빈칸·0은 같은 것으로, 숫자는 값으로, 그 밖은 띄어쓰기를 지우고 비교 */
  function historySame(draft, past, number) {
    const nil = v => v == null || /^\s*[-–—]?\s*$/.test(String(v));
    const a = nil(draft) ? '0' : number(numericText(draft), true), b = nil(past) ? '0' : number(numericText(past), true);
    if (a !== null && b !== null) return Number(a) === Number(b);
    return String(draft ?? '').replace(/\s+/g, '') === String(past ?? '').replace(/\s+/g, '');
  }
  function historyNames() {
    const data = historyData();
    return data ? [...new Set(Object.values(data.corps).map(c => c.n[c.n.length - 1]))].sort((a, b) => a.localeCompare(b, 'ko')) : [];
  }

  return {PRETAX, NET, PARENT_NET, PARENT_EQUITY, NCI, CAPITAL, REVENUE, OPERATING, aliases, balanceFailedColumns,
    historyKeyFor, historyCorp, historyLookup, historySame, historyNames,
    resolve: resolveSigned, arithmeticSigns, balanceCheck, balanceDetail, label, stripNote, stripPrefix, numericText, signedAmount, subtract, firstNetLine, statementKey, isNoteTitle,
    fiscalDates, sameClosing, withinCoarseUnit, yearsBefore, expectedClosing, pickReport, companyIdentity, financiallyStructured,
    NO_PRIOR_PERIOD, hasNoPriorPeriod, isPeriodPlaceholder,
    lossRate, isRefixingApplied, parent, nonControlling, equityTable, equityEnds};
})();
if (typeof module !== 'undefined') module.exports = YooMatching;
