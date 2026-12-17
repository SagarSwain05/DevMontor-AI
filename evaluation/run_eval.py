"""Deterministic retrieval/citation/relevance evaluation with live local generation."""
import json,re,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from codementor.rag_lab.pipeline import ingest_documents,retrieve,answer,REFUSAL
from codementor.rag_lab.config import settings
DATA=ROOT/'codementor/rag_lab/data'
CASES=json.loads((ROOT/'evaluation/dataset.json').read_text())
def norm(s):
    """Deterministic token normalization for common inflections and equivalents."""
    aliases={
        'ids':'id','updates':'update','updating':'update','updated':'update',
        'records':'record','duplicating':'duplicate','duplicates':'duplicate',
        'rather':'instead','creating':'create','created':'create','creates':'create',
    }
    return {aliases.get(token,token) for token in re.findall(r"[a-z0-9_]+",s.lower())}

def sanitize_answer(answer_text):
    """Persist citations as source filenames, never developer-local absolute paths."""
    return re.sub(r"\[SOURCE: ([^\]]+)\]",
                  lambda match: f"[SOURCE: {Path(match.group(1)).name}]", answer_text)
def score_case(case,k=4):
    filters=case.get('filters')
    docs=retrieve(case['question'],k=k,filters=filters)
    sources=[Path(d.metadata.get('source','')).name for d in docs]
    expected=case.get('expected_source')
    recall=(1.0 if expected in sources else 0.0) if expected else (1.0 if case['expected_behavior']=='refuse' else 0.0)
    rr=(1/(sources.index(expected)+1) if expected in sources else 0.0) if expected else 1.0
    valid_metadata=all(Path(d.metadata.get('source','')).is_file() and d.metadata.get('filename') and d.metadata.get('document_type') for d in docs)
    started=time.perf_counter(); output=answer(case['question'],session_id='eval-'+case['id'],filters=filters,k=k)
    expected_sources=case.get('expected_sources',[expected] if expected else [])
    cited={Path(x).name for x in output['citations']}
    citation_ok= all(x in cited for x in expected_sources) if expected_sources else not output['citations']
    if case['expected_behavior']=='refuse':
        refusal=REFUSAL.lower() in output['answer'].lower()
        relevance=1.0 if refusal else 0.0
    else:
        refusal=False
        a=norm(output['answer']); exp=norm(case['expected_answer'])
        relevance=len(a&exp)/max(1,len(exp))
    return {'id':case['id'],'question':case['question'],'expected_source':expected,'retrieved_sources':sources,'citations':[Path(x).name for x in output['citations']],'retrieval_recall':recall,'reciprocal_rank':rr,'citation_correct':bool(citation_ok and valid_metadata),'answer_relevance':round(relevance,4),'refusal_correct':bool(refusal) if case['expected_behavior']=='refuse' else None,'latency_ms':output['latency_ms'],'answer':sanitize_answer(output['answer']),'pass':bool(recall and citation_ok and (refusal if case['expected_behavior']=='refuse' else relevance>=0.5))}
def main(output_dir: Path | None = None):
    output_dir = Path(output_dir) if output_dir else ROOT/'evaluation'
    output_dir.mkdir(parents=True, exist_ok=True)
    docs=sorted(p for p in DATA.iterdir() if p.suffix.lower() in {'.txt','.md','.py'})
    ingest_documents(docs)
    rows=[]
    for i,c in enumerate(CASES,1):
        row=score_case(c); rows.append(row)
        print(f"[{i}/{len(CASES)}] {c['id']} recall={row['retrieval_recall']} citation={row['citation_correct']} relevance={row['answer_relevance']} refuse={row['refusal_correct']} latency={row['latency_ms']}ms")
    n=len(rows); metrics={'cases':n,'retrieval_recall_at_4':sum(r['retrieval_recall'] for r in rows)/n,'mrr':sum(r['reciprocal_rank'] for r in rows)/n,'source_citation_correctness':sum(r['citation_correct'] for r in rows)/n,'answer_relevance':sum(r['answer_relevance'] for r in rows)/n,'refusal_accuracy':sum(r['refusal_correct'] for r in rows if r['refusal_correct'] is not None)/max(1,sum(r['refusal_correct'] is not None for r in rows)),'overall_pass_rate':sum(r['pass'] for r in rows)/n,'mean_latency_ms':sum(r['latency_ms'] for r in rows)/n}
    result={'model':settings.llm_model,'embedding_model':settings.embedding_model,'metrics':metrics,'results':rows}
    (output_dir/'results.json').write_text(json.dumps(result,indent=2)+'\n')
    report=['# Evaluation report','',f"Dataset: {n} cases. Model: `{settings.llm_model}`; embeddings: `{settings.embedding_model}`.",'','## Metrics','', '| Metric | Score |','|---|---:|']
    report += [f"| {k} | {v:.3f} |" for k,v in metrics.items()]
    report += ['', '## Per-case outcomes','', '| ID | Category | Recall | Citation | Relevance | Refusal | Pass |','|---|---|---:|---|---:|---|---|']
    report += [f"| {c['id']} | {c['category']} | {r['retrieval_recall']:.0f} | {r['citation_correct']} | {r['answer_relevance']:.2f} | {r['refusal_correct']} | {r['pass']} |" for c,r in zip(CASES,rows)]
    (output_dir/'report.md').write_text('\n'.join(report)+'\n')
    print(json.dumps(metrics,indent=2))
if __name__=='__main__':main()
