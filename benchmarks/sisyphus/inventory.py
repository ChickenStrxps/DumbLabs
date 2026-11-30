import argparse, hashlib, importlib.util, json, os, random, subprocess, sys, time
from collections import Counter
from pathlib import Path

# Frozen design: 2 train trees, 2 domain holdouts, 1 distant holdout. Metadata only.
TREES = ['d94f988de87cb3cb107166452dd6c8fd708d4db1','8f4709c8f8c2488b4031fb9d45c0e9383ca22ad2','9069f115b16e7c32bf876b063007c6253a1a5e53','096663fac243f31ed40ab882de2ed256acec3ab2','0e3128675bc0bb1eb24d5f14dca1069e3f94e965']
EXPECTED='16146e04c6dc23a74f0476a84cfa aef59b1a9f3a3c92965600b32593979b3cd7'.replace(' ','')
TRAITS=['tree-blob-size','suffix-count-and-bytes','repeated-queries']
SUFFIXES=('.py','.md','.json','.ts','.js','.lua','.toml','.txt','.yml','.html','.css','.rs','.cpp','.none')
ARMS=['conventional','project','domain','ecosystem']
REPEATS=3
MAX_BYTES=8_000_000
MAX_ENTRIES=50000
TIMEOUT=15

def digest(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def git(root,*args): return subprocess.run(['git','-C',root,*args],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=TIMEOUT).stdout
def acquire(root,tree):
    raw=git(root,'ls-tree','-r','-l','-z',tree)
    if len(raw)>MAX_BYTES: raise RuntimeError('tree metadata byte bound exceeded')
    rows=[]
    for rec in raw.split(b'\0'):
        if not rec: continue
        meta,path=rec.split(b'\t',1); mode,kind,oid,size=meta.split()
        if kind==b'blob': rows.append((path.lower(),int(size)))
    if len(rows)>MAX_ENTRIES: raise RuntimeError('tree entry bound exceeded')
    return rows,raw

def oracle(raw,queries):
    # Independent parser and aggregate: one git-format record at a time, no index.
    result=[]
    for suffix in queries:
        n=total=0
        for rec in raw.split(b'\0'):
            if not rec: continue
            meta,path=rec.split(b'\t',1); fields=meta.split()
            if fields[1]==b'blob' and path.lower().endswith(suffix):
                n+=1; total+=int(fields[3])
        result.append((n,total))
    return result

def work(rows,queries,strategy):
    if strategy=='scan':
        return [(sum(1 for p,s in rows if p.endswith(q)),sum(s for p,s in rows if p.endswith(q))) for q in queries]
    counts=Counter(); sizes=Counter()
    for path,size in rows:
        # Fixed known suffix set, includes the full index construction cost.
        for q in SUFFIXES:
            b=q.encode()
            if path.endswith(b): counts[b]+=1; sizes[b]+=size
    return [(counts[q],sizes[q]) for q in queries]

def evaluate(root,tree,queries,strategy):
    rows,raw=acquire(root,tree)
    actual=work(rows,queries,strategy)
    expected=oracle(raw,queries)
    if actual!=expected: raise RuntimeError('correctness gate failed')

def main():
    p=argparse.ArgumentParser(); p.add_argument('--selector',required=True); p.add_argument('--repo',action='append',required=True); p.add_argument('--receipt',required=True); a=p.parse_args()
    if len(a.repo)!=5: p.error('supply five --repo roots in frozen order')
    before=digest(a.selector)
    if before!=EXPECTED: raise RuntimeError('selector integrity gate failed before scoring')
    for root,tree in zip(a.repo,TREES):
        if git(root,'rev-parse',tree+b'^{tree}' if isinstance(tree,bytes) else tree+'^{tree}').decode().strip()!=tree: raise RuntimeError('tree mismatch')
    runs=[]; rng=random.Random(49271)
    queries=[SUFFIXES[i%len(SUFFIXES)].encode() for i in range(1000)]
    cases=[('domain-a',2,'inventory',queries,TRAITS),('domain-b',3,'inventory',queries,TRAITS),('distant',4,'luau',queries,TRAITS),('single-use',4,'luau',queries[:1],TRAITS),('dissimilar',4,'luau',queries,['unrelated-trait'])]
    # Each first-use and repeat trial independently acquires trees and pays all training.
    for repeat in range(REPEATS):
        for phase in ('first-use','repeat'):
            order=[(c,arm) for c in cases for arm in ARMS]; rng.shuffle(order)
            for (name,idx,domain,qs,traits),arm in order:
                start=time.perf_counter(); observations=[]
                if arm!='conventional':
                    spec=importlib.util.spec_from_file_location('frozen_selector',a.selector); sel=importlib.util.module_from_spec(spec); spec.loader.exec_module(sel)
                    for train in range(2):
                        for strategy in ('scan','index'):
                            t=time.perf_counter(); evaluate(a.repo[train],TREES[train],queries,strategy); elapsed=time.perf_counter()-t
                            observations.append({'project':'train'+str(train),'domain':'inventory','features':TRAITS,'strategy':strategy,'cost':elapsed,'correct':True})
                # Include creation/retrieval of observations and selector call in total.
                rank=(['scan','index'] if arm=='conventional' else sel.select_strategy(observations,{'domain':domain,'traits':traits},['scan','index'],'holdout'+str(idx),arm))
                evaluate(a.repo[idx],TREES[idx],qs,rank[0]); elapsed=time.perf_counter()-start
                if traits!=TRAITS and rank[0]!='scan': raise RuntimeError('abstention gate failed')
                runs.append({'repeat':repeat,'phase':phase,'case':name,'arm':arm,'selected':rank[0],'seconds':elapsed,'correct':True})
    after=digest(a.selector)
    if after!=before: raise RuntimeError('selector integrity gate failed after scoring')
    result={'design':'frozen 2026-11-29; independent git inventory suffix count and byte sums','selector_sha256_before':before,'selector_sha256_after':after,'selector_git_commit':'2fe23d76965a93c7e93340ae04ee85fef15451ca','selector_git_tree':'0317de4ce077a1308ab3a7e23cfa4e8fefd9c1ee','repo_trees':TREES,'bounds':{'metadata_bytes_per_tree':MAX_BYTES,'entries_per_tree':MAX_ENTRIES,'git_timeout_seconds':TIMEOUT,'query_count':1000,'training_repositories':2,'repeats_per_phase':REPEATS},'cache_limit':'first-use and repeat are invocation order only; OS caches are not cleared; no true cold-cache claim','training':'every treatment run separately acquires and evaluates both candidates on each train tree, including independent correctness verification; no shared amortization','runs':runs}
    Path(a.receipt).write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
if __name__=='__main__': main()

