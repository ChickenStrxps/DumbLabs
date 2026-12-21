import argparse, hashlib, importlib.util, json, os, random, re, subprocess, sys, time
from pathlib import Path

# Frozen protocol: source-line exact ASCII-token membership. Two unseen repositories;
# eight different query batches, including a single absent-token batch on fresh data.
EXPECTED='16146e04c6dc23a74f0476a84cfaaef59b1a9f3a3c92965600b32593979b3cd7'
ARMS=['conventional','project','domain','ecosystem','always_index']
REV=['f7c20eb0e3ea2953d57215ec31a974526aa261da','e1841670821264088a71b8ceb54c21e52e085e8a','56ac7ab140f70421b723860ed65b418526f46fde']
TREES=['db68b42d4b460d341accfae986291ad734ce9336','0e3128675bc0bb1eb24d5f14dca1069e3f94e965','16d0686169e04f0d89bf6e636a028a465cb6f063']
FILES=[['src/core.rs','src/library.rs','src/model.rs','src/steam_query.rs','src/workshop.rs'],['src/main.cpp','src/studio_installer.cpp','src/studio_installer.h','patches/native/kernels.cpp'],['index.html']]
WORDS=[['pub','fn','self','Result','String','let','return','file'],['if','return','const','int','void','std','size','buffer'],['const','function','return','class','div','let','style','button']]
TOKEN=re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
TRAITS=['exact','source']
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def git(root,*args): return subprocess.check_output(['git','-C',root,*args],timeout=10)
def acquire(root,i):
    docs=[]
    for name in FILES[i]: docs.extend(git(root,'show',REV[i]+':'+name).decode('utf8').splitlines())
    return docs
def oracle(docs,qs):
    # Independent regex boundary matching; no use of candidate token extraction/index.
    return [[i for i,line in enumerate(docs) if re.search(r'(?<![A-Za-z_0-9])'+re.escape(q)+r'(?![A-Za-z_0-9])',line)] for q in qs]
def work(docs,qs,method):
    if method=='index':
        index={}
        for i,line in enumerate(docs):
            for token in set(TOKEN.findall(line)): index.setdefault(token,[]).append(i)
        return [index.get(q,[]) for q in qs]
    if method=='cache':
        cache={}; out=[]
        for q in qs:
            if q not in cache: cache[q]=[i for i,line in enumerate(docs) if q in TOKEN.findall(line)]
            out.append(cache[q])
        return out
    return [[i for i,line in enumerate(docs) if q in TOKEN.findall(line)] for q in qs]
def batch(k):
    if k==0: return 1,['never_present_amortized_0']
    i=1 if k%2 else 2
    return i,[WORDS[i][(j+k)%8] for j in range(32+k)] + ['never_present_amortized_'+str(k)]
def worker(a):
    start=time.perf_counter_ns(); phases={}; obs=[]
    if a.arm not in ('conventional','always_index'):
        spec=importlib.util.spec_from_file_location('candidate',a.selector); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        docs=acquire(a.repo[0],0); qs=WORDS[0]*3; truth=oracle(docs,qs)
        for method in ('scan','cache','index'):
            t=time.perf_counter_ns(); actual=work(docs,qs,method); cost=time.perf_counter_ns()-t
            if actual!=truth: raise RuntimeError('training correctness gate failed')
            obs.append({'project':'GModManager','domain':'source_tokens','features':TRAITS,'strategy':method,'cost':cost,'correct':True})
        Path(a.store).write_text(json.dumps(obs),encoding='utf8')
    phases['setup_ns']=time.perf_counter_ns()-start
    rounds=[]
    for k in range(8):
        t=time.perf_counter_ns(); i,qs=batch(k)
        if a.arm in ('conventional','always_index'): method='scan' if a.arm=='conventional' else 'index'
        else:
            observations=json.loads(Path(a.store).read_text(encoding='utf8'))
            rank=mod.select_strategy(observations,{'domain':'source_tokens','traits':TRAITS},['scan','cache','index'],['GModManager','luau-studio-patch','TheForgeSplitter'][i],a.arm)
            if sorted(rank)!=['cache','index','scan']: raise RuntimeError('selector order gate failed')
            method=rank[0]
        docs=acquire(a.repo[i],i); expected=oracle(docs,qs); answer=work(docs,qs,method)
        if answer!=expected: raise RuntimeError('held-out correctness gate failed')
        rounds.append({'batch':k,'repository':['GModManager','luau-studio-patch','TheForgeSplitter'][i],'queries':len(qs),'selected':method,'elapsed_ns':time.perf_counter_ns()-t,'correct':True})
    print(json.dumps({'setup_ns':phases['setup_ns'],'rounds':rounds}))
def main():
    p=argparse.ArgumentParser(); p.add_argument('--selector',required=True); p.add_argument('--repo',action='append',required=True); p.add_argument('--receipt'); p.add_argument('--worker',action='store_true'); p.add_argument('--arm'); p.add_argument('--store'); p.add_argument('--seed',type=int,default=913); a=p.parse_args()
    if len(a.repo)!=3: p.error('three --repo arguments required: training, C++ holdout, HTML holdout')
    if a.worker: worker(a); return
    before=sha(a.selector)
    if before!=EXPECTED: raise RuntimeError('candidate hash mismatch')
    for root,rev,tree in zip(a.repo,REV,TREES):
        if git(root,'rev-parse',rev+'^{tree}').decode().strip()!=tree: raise RuntimeError('corpus tree mismatch')
    selector_root=str(Path(a.selector).parent)
    if git(selector_root,'rev-parse','HEAD^{tree}').decode().strip()!='0317de4ce077a1308ab3a7e23cfa4e8fefd9c1ee': raise RuntimeError('candidate tree mismatch')
    script_hash=sha(__file__); order=ARMS[:]; random.Random(a.seed).shuffle(order); runs={}
    for arm in order:
        store=str(Path(a.receipt).parent/('store-'+str(a.seed)+'-'+arm+'.json'))
        if Path(store).exists(): Path(store).unlink()
        cmd=[sys.executable,'-B',str(Path(__file__).resolve()),'--worker','--selector',a.selector,'--arm',arm,'--store',store]
        for root in a.repo: cmd+=['--repo',root]
        t=time.perf_counter_ns(); output=subprocess.check_output(cmd,timeout=45); wall=time.perf_counter_ns()-t
        data=json.loads(output); measured=data['setup_ns']+sum(x['elapsed_ns'] for x in data['rounds']); data['startup_and_process_overhead_ns']=max(0,wall-measured); data['total_ns']=wall
        cumulative=data['setup_ns']+data['startup_and_process_overhead_ns']
        for row in data['rounds']:
            cumulative+=row['elapsed_ns']; row['cumulative_ns']=cumulative
        runs[arm]=data
    after=sha(a.selector)
    if after!=before or sha(__file__)!=script_hash: raise RuntimeError('integrity gate failed after scoring')
    comparisons={}
    for arm in ARMS[1:]:
        diffs=[runs[arm]['rounds'][i]['cumulative_ns']-runs['conventional']['rounds'][i]['cumulative_ns'] for i in range(8)]
        comparisons[arm]={'difference_vs_scan_ns':diffs,'first_crossover_batch':next((i for i,x in enumerate(diffs) if x<0),None),'sustained_crossover_batch':next((i for i in range(8) if all(x<0 for x in diffs[i:])),None),'final_difference_vs_scan_ns':runs[arm]['total_ns']-runs['conventional']['total_ns'],'final_difference_vs_always_index_ns':runs[arm]['total_ns']-runs['always_index']['total_ns']}
    receipt={'protocol':'amortized exact-token v1','evaluator_sha256':script_hash,'candidate_sha256_before':before,'candidate_sha256_after':after,'candidate_commit':'2fe23d76965a93c7e93340ae04ee85fef15451ca','candidate_tree':'0317de4ce077a1308ab3a7e23cfa4e8fefd9c1ee','corpus_commits':REV,'corpus_trees':TREES,'seed':a.seed,'arm_order':order,'runs':runs,'comparisons':comparisons,'limits':'Independent regex oracle charged per batch and training; one-query stress is batch 0; OS caches not cleared; persisted observations reopened each task; indexes rebuilt per task; subprocess startup charged; 8 distinct batches on two true held-out repositories, not eight repositories; no memory, dollar, or whole-agent measurement. Negative differences mean faster than scan. Timing includes git acquisition, verification and Python process overhead; source and query counts are bounded by pinned files and batches.'}
    Path(a.receipt).write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf8')
if __name__=='__main__': main()
