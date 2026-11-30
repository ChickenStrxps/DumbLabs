import argparse, hashlib, importlib.util, json, random, re, subprocess, sys, time
from pathlib import Path

# Frozen protocol: exact ASCII-token line membership, independent regex oracle.
REVS=['f7c20eb0e3ea2953d57215ec31a974526aa261da','e1841670821264088a71b8ceb54c21e52e085e8a','56ac7ab140f70421b723860ed65b418526f46fde','ddecf89afb52e8929e8883a1cc50ada74a1b9d36']
TREES=['db68b42d4b460d341accfae986291ad734ce9336','0e3128675bc0bb1eb24d5f14dca1069e3f94e965','16d0686169e04f0d89bf6e636a028a465cb6f063','3d184ebfce41e9cad2cdea99749635cf67d37dd0']
FILES=[['src/core.rs','src/library.rs','src/model.rs','src/steam_query.rs','src/workshop.rs'],['src/main.cpp','src/studio_installer.cpp','src/studio_installer.h','patches/native/kernels.cpp'],['index.html'],['README.md','docs/DEVELOPMENT.md','docs/VERIFICATION.md']]
WORDS=[['pub','fn','self','Result','String','let','return','file'],['if','return','const','int','void','std','size','buffer'],['const','function','return','class','div','let','style','button'],['the','and','media','to','a','project','file','is']]
TRAITS=['exact','source']; TOKEN=re.compile(r'[A-Za-z_][A-Za-z_0-9]*'); ARMS=['full','sample','scan','index','rg']
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def git(root,*args): return subprocess.check_output(['git','-C',root,*args],timeout=15)
def acquire(root,i):
    docs=[]
    for name in FILES[i]: docs.extend(git(root,'show',REVS[i]+':'+name).decode('utf8').splitlines())
    if len(docs)>50000: raise RuntimeError('record bound')
    return docs
def oracle(docs,qs): return [[i for i,line in enumerate(docs) if re.search(r'(?<![A-Za-z_0-9])'+re.escape(q)+r'(?![A-Za-z_0-9])',line)] for q in qs]
def work(docs,qs,method):
    if method=='index':
        idx={}
        for i,line in enumerate(docs):
            for token in set(TOKEN.findall(line)): idx.setdefault(token,[]).append(i)
        return [idx.get(q,[]) for q in qs]
    if method=='cache':
        cache={}; out=[]
        for q in qs:
            if q not in cache: cache[q]=[i for i,line in enumerate(docs) if q in TOKEN.findall(line)]
            out.append(cache[q])
        return out
    if method=='rg':
        data=('\n'.join(docs)+'\n').encode('utf8'); out=[]
        for q in qs:
            # ripgrep's ASCII word boundaries with line numbers; distinct full queries charged.
            pat=r'(^|[^A-Za-z_0-9])'+re.escape(q)+r'([^A-Za-z_0-9]|$)'
            p=subprocess.run(['rg','--no-config','--text','--line-number','--color','never',pat],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15)
            if p.returncode not in (0,1): raise RuntimeError('rg failed')
            out.append([int(line.split(b':',1)[0])-1 for line in p.stdout.splitlines()])
        return out
    return [[i for i,line in enumerate(docs) if q in TOKEN.findall(line)] for q in qs]
def load(path):
    spec=importlib.util.spec_from_file_location('candidate',path); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod
def worker(a):
    start=time.perf_counter_ns(); rank=None
    if a.arm in ('full','sample'):
        mod=load(a.candidate); docs=acquire(a.repo[0],0)
        if a.arm=='sample': docs=mod.calibration_sample(docs,32)
        qs=WORDS[0]*3; truth=oracle(docs,qs); obs=[]
        for method in ('scan','cache','index'):
            t=time.perf_counter_ns(); actual=work(docs,qs,method); elapsed=time.perf_counter_ns()-t
            if actual!=truth: raise RuntimeError('training correctness')
            obs.append({'project':'training','domain':'source_tokens','features':TRAITS,'strategy':method,'cost':elapsed,'correct':True})
        # Serialize and reopen observations as a retrieval cost.
        store=Path(a.store); store.write_text(json.dumps(obs),encoding='utf8')
    setup=time.perf_counter_ns()-start; rounds=[]
    # Fresh acquired repository per batch, fixed order; the first is adverse.
    for k,i in enumerate([1,1,2,3,1,2,3]):
        t=time.perf_counter_ns(); qs=['never_present_calibration'] if k==0 else [WORDS[i][(j+k)%8] for j in range(24+k)]+['never_present_calibration']
        if a.arm in ('full','sample'):
            observations=json.loads(Path(a.store).read_text(encoding='utf8'))
            rank=mod.select_strategy(observations,{'domain':'source_tokens','traits':TRAITS},['scan','cache','index'],'holdout','domain')
            if sorted(rank)!=['cache','index','scan']: raise RuntimeError('ranking integrity')
            method=rank[0]
        else: method=a.arm
        docs=acquire(a.repo[i],i); expected=oracle(docs,qs); answer=work(docs,qs,method)
        if answer!=expected: raise RuntimeError('held-out correctness: '+str((a.arm,k)))
        rounds.append({'batch':k,'repo':i,'queries':len(qs),'rank':rank,'method':method,'elapsed_ns':time.perf_counter_ns()-t,'correct':True})
    print(json.dumps({'setup_ns':setup,'rounds':rounds}))
def main():
    p=argparse.ArgumentParser(); p.add_argument('--candidate',required=True); p.add_argument('--repo',action='append',required=True); p.add_argument('--receipt',required=True); p.add_argument('--worker',action='store_true'); p.add_argument('--arm'); p.add_argument('--store'); a=p.parse_args()
    if len(a.repo)!=4: p.error('four repositories required')
    if a.worker: worker(a); return
    before=sha(a.candidate); script=sha(__file__)
    for root,rev,tree in zip(a.repo,REVS,TREES):
        if git(root,'rev-parse',rev+'^{tree}').decode().strip()!=tree: raise RuntimeError('corpus mismatch')
    mod=load(a.candidate)
    for n in (0,1,31,32,33,100,101):
        data=list(range(n)); got=mod.calibration_sample(data)
        expected=data if n<=32 else [data[i*(n-1)//31] for i in range(32)]
        if got!=expected: raise RuntimeError('sampling correctness')
    runs=[]
    for repeat in range(3):
        order=ARMS[repeat:]+ARMS[:repeat]
        for arm in order:
            store=str(Path(a.receipt).parent/('observations-'+str(repeat)+'-'+arm+'.json'))
            cmd=[sys.executable,'-B',str(Path(__file__).resolve()),'--worker','--candidate',a.candidate,'--receipt',a.receipt,'--arm',arm,'--store',store]
            for root in a.repo: cmd+=['--repo',root]
            t=time.perf_counter_ns(); output=subprocess.check_output(cmd,timeout=90); wall=time.perf_counter_ns()-t
            data=json.loads(output); overhead=max(0,wall-data['setup_ns']-sum(x['elapsed_ns'] for x in data['rounds'])); cumulative=data['setup_ns']+overhead
            for row in data['rounds']: cumulative+=row['elapsed_ns']; row['cumulative_ns']=cumulative
            runs.append({'repeat':repeat,'arm':arm,'total_ns':wall,'overhead_ns':overhead,**data})
    after=sha(a.candidate)
    if after!=before or sha(__file__)!=script: raise RuntimeError('source changed during scoring')
    result={'protocol':'calibration sampling v1; fixed order; 3 rotated paired repeats','candidate_sha256_before':before,'candidate_sha256_after':after,'evaluator_sha256':script,'corpus_commits':REVS,'corpus_trees':TREES,'sample_checks':[0,1,31,32,33,100,101],'arms':ARMS,'runs':runs,'limits':'Seven batches across three held-out projects, one single-query batch. One training project. Process startup, Git reads, oracle, sampling and selector storage charged. RG is a native compiled scan per query; index is Python; no native compiled index comparator. Warm caches uncontrolled, no memory or monetary cost measured. Source is ASCII-token line membership, not broader tasks.'}
    Path(a.receipt).write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
if __name__=='__main__': main()
