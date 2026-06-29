# 세법 출처기반 챗봇 (프로토타입)

법령·판례·예규(해석례)를 **근거로만** 답하고, 사용자가 **원문을 직접 확인**할 수 있는 세법 Q&A 챗봇.

## 핵심 설계
- **출처 기반 답변**: LLM은 검색된 원문 청크만 근거로 사용하고, 모든 주장에 `[번호]` 인용을 단다. 근거가 없으면 "확인되지 않습니다"라고 답해 환각을 차단. (요구사항 #2)
- **출처 제공**: 답변 하단에 law.go.kr 원문 링크 + 발췌를 표시. (요구사항 #3)
- **하이브리드 검색**: BM25(키워드) + 벡터(의미)를 RRF로 융합. (요구사항 #4)
- **멀티턴 대화**: 후속 질문을 이전 대화 맥락으로 재구성(condense)해 검색·답변. (요구사항 #1)
- **답변 구조**: 결론 → 근거(유형별) → 주요 근거 원문.
- **다중 세션 + 영속화**: 여러 대화를 만들고 `data/sessions/*.json`에 저장 → 재실행해도 유지.
- **출처 패널**: 답변에 인용된 조문·판례·예규를 우측에 표시, 클릭 시 원문(law.go.kr/NTS) 열림.
- **교체 가능**: LLM은 `LLM_MODEL` 한 줄로, 임베딩은 `EMBED_BACKEND`로 교체.

## 구조
```
taxbot/
├─ config.py            # 설정 (.env 로드)
├─ ingest/
│  ├─ lawgo_client.py   # law.go.kr Open API 클라이언트
│  ├─ fetch.py          # 검색→본문조회→정규화→records.jsonl
│  ├─ chunk.py          # 조문/판례/해석례 단위 청킹
│  └─ index.py          # 임베딩→ChromaDB 적재
├─ rag/
│  ├─ embedder.py       # BGE-m3(local) / OpenAI 교체
│  ├─ retriever.py      # BM25 + 벡터 RRF 하이브리드 검색
│  ├─ llm.py            # LiteLLM 추상화 (Claude 등 교체)
│  └─ pipeline.py       # 추가질문 → 검색 → 출처기반 답변
└─ app.py               # Streamlit UI
```

## 설치 & 실행
```bash
pip install -r requirements.txt
cp .env.example .env        # ANTHROPIC_API_KEY 입력 (OC키는 입력됨)

python -m ingest.fetch      # 1) 원문 수집 → data/raw/records.jsonl
python -m ingest.index      # 2) 임베딩 + 벡터 인덱싱 → data/chroma
streamlit run home.py       # 3) 챗봇 + 자료 현황 대시보드 실행
```

## 데이터 출처 현황
| 종류 | 출처 | 상태 |
|------|------|------|
| 법령·시행령·시행규칙 (조문) | 국가법령정보센터 Open API | ✅ 조문 단위 |
| 부칙 | 국가법령정보센터 Open API | ✅ 부칙단위(시행일·경과조치) |
| 판례 | 국가법령정보센터 Open API (`prec`) | ✅ 판시사항·판결요지·본문 |
| **조세심판원 결정례** | 국가법령정보센터 Open API (`ttSpecialDecc`) | ✅ **전문**(재결요지·주문·이유·관련법령) |
| 행정규칙 (예규·고시·훈령·지침) | 국가법령정보센터 Open API (`admrul`) | ✅ 원천징수 업무처리지침·적용지역 고시 등 |
| **국세청 질의회신** | 국가법령정보센터 Open API (`ntsCgmExpc`) | ⚠️ 목록·요지·NTS링크만 (본문은 API 미제공) |
| 법령해석례 | 국가법령정보센터 Open API (`expc`) | ⚠️ 법제처 해석례만 → 세무 희소 |
| **세법 집행기준** (양도·종합소득세) | NTS PDF (`downloadPDFFile.do`) | ✅ **전문**(PDF 파싱) — 763항목 |
| **국세청 질의회신** | NTS `action.do`(ASIQTB002PR01) | ✅ **요지+회신 본문**(123건) |

> **출처별 확인 결과**:
> - 조세심판원 결정례는 law.go.kr `ttSpecialDecc` target으로 **전문**까지 직접 수집 가능 (korean-law-mcp가 알려준 target을 직접 호출).
> - 국세청 질의회신은 `ntsCgmExpc` target으로 **목록·요지·링크만** 제공(법제처 API에 본문 없음). 본문과 세법 집행기준은 NTS(taxlaw.nts.go.kr)에만 있음.
>
### 세법 집행기준 수집 (PDF, 반자동)
집행기준 본문은 NTS에서 **세목별 PDF 1개**(elevisor DRM)로만 제공되어 일반 요청으로는 받기 어렵다.
브라우저로 1회 저장한 뒤(연 1회 갱신) PDF를 파싱한다.

1. NTS 집행기준 상세 페이지 접속: `https://taxlaw.nts.go.kr/st/USESTE001M.do` → 세목 선택(예: 양도소득세)
2. 브라우저 콘솔에서 PDF를 저장 (iframe의 PDF를 다운로드):
   ```js
   const f=document.querySelector('iframe');
   const url=new URL(f.src,location.href).searchParams.get('file');
   fetch(url,{credentials:'include'}).then(r=>r.blob()).then(b=>{
     const a=document.createElement('a'); a.href=URL.createObjectURL(b);
     a.download='jhg_양도소득세_2024.pdf'; a.click();
   });
   ```
3. 저장한 PDF를 `data/jhg_pdf/` 로 이동 (파일명 규칙 `jhg_<세목>_<연도>.pdf`)
4. `python -m ingest.jhg_pdf` → `data/raw/records_jhg.jsonl` 생성 → `python -m ingest.index` 재색인

> **질의회신 본문**: NTS 내부 `POST /action.do`(actionId=`ASIQTB002PR01`, paramData=`{dcmDVO:{ntstDcmId}}`)로 요지·회신 본문을 직접 조회(세션·DRM 불필요, Python 재현 가능). `ingest/nts_client.py` 참조.

## 교체 가이드
- **LLM**: `.env`의 `LLM_MODEL` 변경 (`anthropic/claude-opus-4-8`, `openai/gpt-4o`, `gemini/gemini-1.5-pro` …)
- **임베딩**: `EMBED_BACKEND=openai` 로 변경 (정확도↑, 단 데이터 외부 전송)
- **수집 범위**: `ingest/fetch.py`의 `SEED_LAWS`, `SEED_KEYWORDS` 수정
