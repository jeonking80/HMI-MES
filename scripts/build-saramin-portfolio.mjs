/** Build the 2-page A4 portrait Saramin portfolio summary PDF with clickable instant-play demo link. */
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { resolve, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const output = resolve(root, 'apps/web/public/portfolio');
await mkdir(output, { recursive: true });

const DEMO_PLAYER_URL = 'https://hmi-mes.vercel.app/portfolio/demo.html';
const LIVE_APP_URL = 'https://hmi-mes.vercel.app';
const FULL_PDF_URL = 'https://hmi-mes.vercel.app/portfolio/hmi-mes-portfolio.pdf';
const PORTFOLIO_DOCS_URL = 'https://github.com/jeonking80/portfolio/tree/main/HMI-MES';

const facts = JSON.parse(await readFile(resolve(root, 'docs/assets/portfolio/facts.json'), 'utf8'));
const tests = JSON.parse(await readFile(resolve(root, 'docs/assets/portfolio/test-result.json'), 'utf8'));
const css = await readFile(resolve(root, 'scripts/portfolio-2p.css'), 'utf8');

const asset = async (name) =>
  'data:image/png;base64,' +
  (await readFile(resolve(root, 'docs/assets/portfolio', `${name}.png`))).toString('base64');

const n = (v) => Number(v).toLocaleString('ko-KR');
const totalPy = tests.python_passed + tests.python_failed + tests.python_errors;

const imgMonitor = await asset('11-monitor-running');
const imgControl = await asset('10-control-setpoint');
const imgTrends = await asset('13-trends');
const imgReports = await asset('18b-report-detail');
const imgPoster = existsSync(resolve(output, 'demo-poster.png'))
  ? 'data:image/png;base64,' + (await readFile(resolve(output, 'demo-poster.png'))).toString('base64')
  : imgMonitor;

const html = `<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>HMI · MES 설비 운영 시스템 — 포트폴리오 요약 (2쪽)</title>
  <style>${css}</style>
</head>
<body>

<section class="page">
  <header class="p1-head">
    <div>
      <div class="eyebrow">SMART FACTORY PORTFOLIO SUMMARY · HMI / MES</div>
      <h1>HMI · MES 설비 운영 시스템</h1>
      <p class="sub">버튼을 누른 것과 설비가 실제로 움직인 것을 끝까지 구분하는, 암호화 OPC UA 기반 웹 HMI·MES</p>
      <div class="stack-pills">
        <span class="pill">Python 3.12 · FastAPI</span>
        <span class="pill">PostgreSQL 17 · Alembic</span>
        <span class="pill">OPC UA (Basic256Sha256)</span>
        <span class="pill">React 19 · TypeScript</span>
        <span class="pill">Docker · GitHub Actions</span>
        <span class="pill">Vercel · Neon</span>
      </div>
    </div>
    <div class="author-box">
      <strong>전우석 (지원자)</strong>
      초기 구현 ${facts.period}<br/>
      전체 CI 통과 ${tests.date}<br/>
      설계·규칙 결정 · 검수 · 조율
    </div>
  </header>

  <a class="video-cta" href="${DEMO_PLAYER_URL}">
    <div class="video-thumb">
      <img src="${imgPoster}" alt="실제 운전 중인 라인 모니터링 시연 영상 썸네일" />
      <div class="play-badge">
        <div class="play-circle">
          <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z" fill="#fff"/></svg>
        </div>
      </div>
      <span class="play-label">▶ 01:22 · CLICK TO PLAY</span>
    </div>
    <div class="video-text">
      <div class="v-kicker">LIVE SYSTEM DEMO VIDEO · 클릭 즉시 재생</div>
      <h2>▶ 실제 OPC UA · PostgreSQL 연동 시연 영상 바로 재생</h2>
      <p>로그인 → 3대 설비 48개 태그 실시간 감시 → 운전 중 실링 온도 설정 변경(150→155 ℃) → 알람 발생·작업자 확인(ACK) → 정상 종료·최종 정산(SETTLED) → 트렌드·보고서·대시보드·SPC까지 실제 실행을 녹화했습니다.</p>
      <span class="video-url-pill">▶ ${DEMO_PLAYER_URL.replace('https://', '')} 바로 재생 ↗</span>
    </div>
  </a>

  <nav class="quick-links" aria-label="관련 링크">
    <a class="primary" href="${DEMO_PLAYER_URL}">▶ 시연 영상 바로 재생 ↗</a>
    <a href="${LIVE_APP_URL}">공개 데모 열기 ↗</a>
    <a href="${FULL_PDF_URL}">상세 포트폴리오 (14쪽 PDF) ↗</a>
    <a href="${PORTFOLIO_DOCS_URL}">포트폴리오 문서 저장소 ↗</a>
  </nav>

  <section class="metrics4" aria-label="핵심 실측 지표">
    <div class="metric-card">
      <strong>${n(tests.python_passed)} + ${tests.web_passed}</strong>
      <b>자동화 시험 100% 통과</b>
      <span>Python ${n(totalPy)} · 웹 ${tests.web_passed} · 실패 0</span>
    </div>
    <div class="metric-card">
      <strong>${facts.tables} / ${facts.immutable_tables} / ${facts.triggers}</strong>
      <b>PostgreSQL 데이터 무결성</b>
      <span>테이블 ${facts.tables} · 불변 보호 ${facts.immutable_tables} · 트리거 ${facts.triggers}</span>
    </div>
    <div class="metric-card">
      <strong>48 태그</strong>
      <b>실제 암호화 OPC UA</b>
      <span>Basic256Sha256 서명·암호화 · 3대 설비</span>
    </div>
    <div class="metric-card">
      <strong>208.3초</strong>
      <b>30분 단절 FIFO 복구</b>
      <span>7일 이력 p95 1.34~1.40초 (로컬 실측)</span>
    </div>
  </section>

  <section>
    <h2 class="sec-h">시스템 아키텍처 <small>KULS 공개 HMI 구성예시(현장설비 → Master PLC → OPC 서버 → HMI·MES → 모니터링)를 두 앱으로 분리 구현</small></h2>
    <div class="arch-wrap">
      <div class="zone">
        <span class="zone-tag">앱 A · 운영 시스템 (Vercel · Neon PostgreSQL)</span>
        <div class="a-box">웹 HMI / MES (React 19 · TypeScript)<small>메뉴 화면 ${facts.screens}종 · WS/폴링 전환 · 모바일(390px) 대응</small></div>
        <div class="a-arrow">↕ HTTPS · 세션 쿠키 · CSRF · Origin 검사</div>
        <div class="a-two">
          <div class="a-box dark">FastAPI 서버리스 3분리<small>화면·제어 / 수집 / 분석 독립</small></div>
          <div class="a-box dark">Neon PostgreSQL 17<small>테이블 ${facts.tables} · 트리거 ${facts.triggers} · 이관 ${facts.migrations}</small></div>
        </div>
      </div>
      <div class="zone plant">
        <span class="zone-tag">앱 B · 설비 시뮬레이터 &amp; I/O 게이트웨이</span>
        <div class="a-two">
          <div class="a-box">I/O 게이트웨이<small>SQLite FIFO · 커밋 ACK 후 삭제</small></div>
          <div class="a-box">런타임 에이전트<small>원격 전원 · 60분 자동 정지</small></div>
        </div>
        <div class="a-arrow">↕ OPC UA · Basic256Sha256 서명·암호화 · 인증서 검증</div>
        <div class="a-box brown">설비 시뮬레이터 · 가상 Master PLC<small>투입·실링·배출 공정 → PLC 최종 판정 → SQLite 원자 저장</small></div>
      </div>
    </div>
    <div class="arch-bridge">두 앱은 DB와 메모리를 공유하지 않고 실제 OPC UA · 인증된 HTTPS API(서비스 토큰 · 커밋 ACK)로만 통신합니다.</div>
  </section>

  <section>
    <h2 class="sec-h">현장 문제와 핵심 설계 4원칙</h2>
    <div class="rules4">
      <div class="rule-card">
        <b>① 제어 요청과 실행 결과 분리 (원래 command_id 추적)</b>
        <p>화면은 요청만 보내고 허용 여부는 가상 PLC가 최종 판정합니다. 응답이 끊겨도 새 ID로 자동 재실행하지 않고 원래 ID로 결과만 조회합니다.</p>
      </div>
      <div class="rule-card">
        <b>② 단절·불명은 0이나 정상으로 대체하지 않음</b>
        <p>모든 태그에 원천·수집·저장 시각과 품질을 저장합니다. 통신 단절·지연 구간은 화면과 보고서 모두에서 "불명"으로 명시합니다.</p>
      </div>
      <div class="rule-card">
        <b>③ 단일 트랜잭션 · 정렬 권고 잠금으로 중복 차단</b>
        <p>수집 묶음 해시·사건 ID 중복 제거·실적·처리 커서를 한 트랜잭션에 커밋하고, 정렬된 사건 ID 권고 잠금으로 교착을 막습니다.</p>
      </div>
      <div class="rule-card">
        <b>④ 재공 0 · 설비 최종 요약 대조 후에만 작업 전환</b>
        <p>종료 시 신규 투입 중단, 재공 정리, 설비 최종 수량 대조(SETTLED)를 끝낸 뒤에만 다음 작업을 연결해 수량 혼입을 막습니다.</p>
      </div>
    </div>
  </section>

  <footer>
    <span>전우석 · HMI-MES 설비 운영 시스템 포트폴리오 요약</span>
    <span>01 / 02</span>
  </footer>
</section>

<section class="page">
  <header class="p2-head">
    <h1>실제 운전 화면 · 핵심 기술 검증 · 본인 기여</h1>
    <span>2026-10-29 공개 배포 실제 운전 촬영 · ${tests.date} 커밋 ${tests.commit} 전체 CI 통과</span>
  </header>

  <section>
    <h2 class="sec-h">실제 운전 화면 4종 <small>작업 실행 3건(WO-20261029-001 등)을 실제 생산 → 종료 → 정산까지 운전하며 촬영</small></h2>
    <div class="shots4">
      <figure class="shot-card">
        <div class="shot-frame"><img src="${imgMonitor}" alt="라인 모니터링 화면" /></div>
        <figcaption><b>① 라인 모니터링</b>3대 설비 공정도, 실시간 운전 상태, 양품·불량·재공, PLC 통신 상태</figcaption>
      </figure>
      <figure class="shot-card">
        <div class="shot-frame"><img src="${imgControl}" alt="운전 제어 설정 변경 화면" /></div>
        <figcaption><b>② 운전 제어</b>5단계 진행 바와 운전 중 온도·속도·공압 설정 변경(허용 폭 검사)</figcaption>
      </figure>
      <figure class="shot-card">
        <div class="shot-frame"><img src="${imgTrends}" alt="설비 트렌드 화면" /></div>
        <figcaption><b>③ 설비 트렌드</b>실링 온도 150 → 155 ℃ 실제 변화 추이와 시계·품질 근거 구분</figcaption>
      </figure>
      <figure class="shot-card">
        <div class="shot-frame"><img src="${imgReports}" alt="실적 보고서 화면" /></div>
        <figcaption><b>④ 실적 · 보고서</b>회차별 정산 수량, 가동·정지·불명 시간 타임라인과 CSV 내려받기</figcaption>
      </figure>
    </div>
  </section>

  <section>
    <h2 class="sec-h">기술 구현 · 동시성 · 보안 · 검증 요약</h2>
    <table class="eng-table">
      <thead>
        <tr><th>영역</th><th>기술 · 장치</th><th>해결한 문제와 검증 근거</th></tr>
      </thead>
      <tbody>
        <tr>
          <td>설비 연동 · 복구</td>
          <td>OPC UA (asyncua)<br/>SQLite FIFO 버퍼</td>
          <td>Basic256Sha256 서명·암호화 및 인증서 검증. 통신 단절 시 디스크에 적재하고 DB 커밋 ACK 후에만 삭제(30분 단절 1,800건 → 208.3초 복구, CX-19).</td>
        </tr>
        <tr>
          <td>동시성 · DB 무결성</td>
          <td>PostgreSQL 17<br/>SQLAlchemy Core · Alembic</td>
          <td>사건 ID 정렬 권고 잠금 + 묶음 해시 충돌 감지 + 대기열 부분 고유 인덱스. ${facts.immutable_tables}개 이력 테이블 UPDATE/DELETE 차단 트리거, 마이그레이션 ${facts.migrations}개 관리.</td>
        </tr>
        <tr>
          <td>보안 · 권한</td>
          <td>역할 4종 × 권한 9종<br/>scrypt · CSRF · Origin</td>
          <td>조회자·작업자·생산 담당자·설비 관리자 권한을 서버에서 강제. 세션 만료(30분/8시간), 초기 암호 변경 강제, 게스트 쓰기 403, 게이트웨이 서비스 토큰 분리.</td>
        </tr>
        <tr>
          <td>프론트엔드 · 배포</td>
          <td>React 19 · TypeScript<br/>Vite · Vercel · Neon</td>
          <td>배포 환경별 WS/폴링 전환, 비활성 탭 폴링 중지로 무료 DB 부하 절감. 화면·수집·분석 서버리스 3분리로 조회 지연이 제어 API를 막지 않게 설계.</td>
        </tr>
        <tr>
          <td>자동화 검증 (CI)</td>
          <td>pytest · Docker PG 17<br/>Playwright · Node test</td>
          <td>GitHub Actions에서 전체 <code>check-local.sh</code> 실행 완료 — <strong>Python ${n(tests.python_passed)}개(단위·계약·통합·종단·24시간 압축 용량) + 웹 ${tests.web_passed}개, 실패 0건</strong>(커밋 ${tests.commit}).</td>
        </tr>
      </tbody>
    </table>
  </section>

  <section class="bottom2">
    <div class="info-box">
      <h3>본인 기여 및 AI 협업 방식</h3>
      <ul>
        <li><b>직접 결정·검수한 범위:</b> 기획 방향, 4대 운영 규칙·권한 경계, 화면 직접 운전 검수와 결함 발굴(작업지시 회차 재실행·공압 설정·알람 동선·트렌드 단위 분리), 장애 시 원본 보존·스트림 초기화 복구 판단.</li>
        <li><b>개발·검증 조율:</b> 작업지시서(${facts.codex_orders}건)와 작업 보고서(${facts.work_reports}건) 단위로 구현(Codex)과 독립 검증(Claude Code) 세션을 분리해 통과 기준을 관리했습니다.</li>
        <li><b>정직한 표기:</b> 코드 작성·시험 생성·문서화는 AI와 협업했으며, 모든 코드를 단독 작성했다고 표현하지 않습니다.</li>
      </ul>
    </div>
    <div class="info-box honest">
      <h3>구현 범위와 한계 (먼저 밝힙니다)</h3>
      <ul>
        <li><b>프로토타입 범위:</b> 실물 PLC가 아닌 소프트웨어 설비 시뮬레이터 기반이며, 상용 현장 운영 성과가 아닙니다.</li>
        <li><b>의도적 제외 항목:</b> 8시간 연속 운전 시험, 공개 배포의 알람 생성 규칙 연결(로컬·CI 종단 시험에서는 검증 완료).</li>
        <li><b>성능 기록 범위:</b> 30분 단절 복구(208.3초)와 7일 이력 조회(p95 1.34~1.40초)는 과거 로컬 구성 실측이며 공개 배포에서 재측정하지 않았습니다.</li>
      </ul>
    </div>
  </section>

  <div class="cta-strip">
    <a class="cta-play" href="${DEMO_PLAYER_URL}">▶ 시연 영상 바로 재생 (클릭 시 즉시 재생) ↗</a>
    <div class="cta-links">
      <a href="${LIVE_APP_URL}">공개 데모 ↗</a>
      <a href="${FULL_PDF_URL}">상세 14쪽 PDF ↗</a>
      <a href="${PORTFOLIO_DOCS_URL}">문서 저장소 ↗</a>
    </div>
  </div>

  <footer>
    <span>전우석 · HMI-MES 설비 운영 시스템 · 사람인 제출용 2쪽 요약</span>
    <span>02 / 02</span>
  </footer>
</section>

</body>
</html>
`;

if (/github\.com\/jeonking80\/HMI-MES/i.test(html)) {
  throw new Error('Code repository link found in recruiter portfolio PDF');
}

const htmlPath = resolve(output, 'hmi-mes-portfolio-2p.html');
const pdfPath = resolve(output, 'hmi-mes-portfolio-2p.pdf');
await writeFile(htmlPath, html, 'utf8');

const chromeCandidates = [
  process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
  '/usr/bin/chromium-browser',
].filter(Boolean);

const chrome = chromeCandidates.find((p) => existsSync(p));
if (!chrome) {
  throw new Error('No Chrome/Chromium executable found for PDF rendering');
}

execFileSync(
  chrome,
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    '--print-to-pdf-no-header',
    `--print-to-pdf=${pdfPath}`,
    pathToFileURL(htmlPath).href,
  ],
  { stdio: 'inherit' },
);

console.log(
  JSON.stringify({
    html: 'apps/web/public/portfolio/hmi-mes-portfolio-2p.html',
    pdf: 'apps/web/public/portfolio/hmi-mes-portfolio-2p.pdf',
    demo_url: DEMO_PLAYER_URL,
  }),
);
