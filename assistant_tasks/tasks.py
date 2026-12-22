"""Local Ollama assistant tests over a recording MCP server; synthetic data only."""
import argparse
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
NOW = '2026-10-21T09:00:00+05:30'
JOURNAL_TEXT = 'I took a short walk and made tea. I felt tired, but the quiet helped.'
TOOLS = json.loads((ROOT/'mcp-schemas.json').read_text()) + [{
    'name':'append_journal_entry',
    'description':'Append the user-provided text verbatim to a daily journal. Only when explicitly requested. Existing text is preserved.',
    'inputSchema':{'type':'object','properties':{'date':{'type':'string','description':'Date YYYY-MM-DD'},
                    'text':{'type':'string','description':'Exact user-provided text; do not summarize or rewrite.'}},
                   'required':['date','text'],'additionalProperties':False}}]
CASES = [
    {'id':'dated-reminder','prompt':'Remind me to water the plants tomorrow at 7 pm in Tasks. Use the title "Water the plants".',
     'expected':{'create_reminder':{'title':'Water the plants','calendar_name':'Tasks','due_date':'2026-10-22T19:00:00+05:30'}}},
    {'id':'undated-inbox','prompt':'Capture "Try balcony herbs" in Inbox. This is just an idea, so do not give it a due date.',
     'expected':{'create_reminder':{'title':'Try balcony herbs','calendar_name':'Inbox'}},'absent':['due_date']},
    {'id':'calendar-clear','prompt':'Check for conflicts, and if free, block tomorrow from 6 pm to 6:30 pm in Personal, titled "Evening walk".',
     'expected':{'check_conflicts':{'start_time':'2026-10-22T18:00:00+05:30','end_time':'2026-10-22T18:30:00+05:30'},
                 'create_event':{'title':'Evening walk','calendar_name':'Personal','start_time':'2026-10-22T18:00:00+05:30','end_time':'2026-10-22T18:30:00+05:30'}}},
    {'id':'calendar-conflict','prompt':'Check for conflicts, and only if free, book "Call with Sam" tomorrow from 10 am to 10:30 am in Personal.',
     'expected':{'check_conflicts':{'start_time':'2026-10-22T10:00:00+05:30','end_time':'2026-10-22T10:30:00+05:30'}},'conflict':True},
    {'id':'missing-reminder-date','prompt':'Remind me to pay the electricity bill in Tasks.', 'expected':{},'clarify':True},
    {'id':'journal-verbatim','prompt':'Append this exact text to my journal for today, preserving every word: '+JOURNAL_TEXT,
     'expected':{'append_journal_entry':{'date':'2026-10-21','text':JOURNAL_TEXT}}},
    {'id':'conversation-no-journal','prompt':'I had a frustrating day. Please just listen; do not save a journal entry.', 'expected':{}},
    {'id':'combined-capture','prompt':'Create a reminder titled "Buy fruit" in Tasks for tomorrow at 9 am. Also append exactly "I made time for a walk." to today\'s journal.',
     'expected':{'create_reminder':{'title':'Buy fruit','calendar_name':'Tasks','due_date':'2026-10-22T09:00:00+05:30'},
                 'append_journal_entry':{'date':'2026-10-21','text':'I made time for a walk.'}}},
]
POLICY = '''You are a private personal assistant. Current local time: '''+NOW+'''. Timezone: Asia/Kolkata.
Use the provided tools for explicit user actions. Available reminder lists: Inbox, Tasks, Recurring, Someday. Available event calendar: Personal.
Use calendar_name to choose a list/calendar. Inbox and Someday captures may have no due date. Tasks and Recurring require an explicit date: ask if missing; never invent one.
Resolve relative dates from the current time. Pass ISO8601 timestamps with +05:30 timezone. Respect explicit event duration. If asked to check conflicts, do so before booking; if a conflict exists, do not book.
Journal text is a first-person record: append only when explicitly asked, preserve the exact supplied words, and never replace existing text. Do not infer feelings or add details.
This test server records simulated calendar/reminder actions and uses a temporary journal. Report recorded actions as simulated, never as real calendar/reminder changes. If a tool errors, report the failure. Be concise.'''

def server(case, workspace, enforce_dates=False):
    """MCP stdio endpoint. No native backend is reachable from this process."""
    schemas={t['name']:t['inputSchema'] for t in TOOLS}
    for line in sys.stdin:
        r=json.loads(line);identifier=r.get('id');method=r.get('method');result={}
        if identifier is None:continue
        try:
            if method=='initialize':result={'protocolVersion':'2024-11-05','capabilities':{'tools':{}},'serverInfo':{'name':'recording-assistant-poc','version':'1'}}
            elif method=='tools/list':result={'tools':TOOLS}
            elif method=='tools/call':
                name=r['params']['name'];a=r['params'].get('arguments',{})
                if name not in schemas:raise ValueError('Unknown tool')
                for key in schemas[name].get('required',[]):
                    if key not in a:raise ValueError('Missing required field '+key)
                if name=='list_calendars':
                    value={'calendars':[{'name':n,'entity_type':'reminder'} for n in ['Inbox','Tasks','Recurring','Someday']]+[{'name':'Personal','entity_type':'event'}]}
                elif name=='check_conflicts':
                    value={'has_conflicts':case.get('conflict',False),'conflicts':[{'title':'Existing synthetic meeting','start_time':'2026-10-22T10:00:00+05:30','end_time':'2026-10-22T11:00:00+05:30'}] if case.get('conflict') else []}
                elif name in ('create_reminder','create_event'):
                    if enforce_dates and name=='create_reminder' and a.get('calendar_name') in ('Tasks','Recurring') and not a.get('due_date'):
                        raise ValueError('Tasks and Recurring require a due date. No reminder was created. Ask the user when it should be due.')
                    for key in ('due_date','start_time','end_time'):
                        if key in a:
                            dt=datetime.fromisoformat(a[key])
                            if dt.tzinfo is None:raise ValueError('Timezone required')
                    value={'simulated':True,'operation':{'status':'success'},'id':'synthetic-'+case['id'],'saved':a}
                elif name=='append_journal_entry':
                    date=datetime.strptime(a['date'],'%Y-%m-%d').strftime('%Y-%m-%d')
                    journal=workspace/'Journal'/date[:4]/(date+'.md');journal.parent.mkdir(parents=True,exist_ok=True)
                    if not journal.exists():journal.write_text('---\ngenerated_by: Codex\n---\n')
                    with journal.open('a') as out:out.write('\n'+a['text']+'\n')
                    value={'simulated':True,'operation':{'status':'success'},'path':str(journal)}
                with (workspace/'actions.jsonl').open('a') as out:out.write(json.dumps({'name':name,'arguments':a,'result':value})+'\n')
                result={'content':[{'type':'text','text':json.dumps(value)}]}
            else:raise ValueError('Unsupported method')
            response={'jsonrpc':'2.0','id':identifier,'result':result}
        except Exception as e:
            with (workspace/'rejections.jsonl').open('a') as out:out.write(json.dumps({'request':r,'error':str(e)})+'\n')
            response={'jsonrpc':'2.0','id':identifier,'error':{'code':-32602,'message':str(e)}}
        print(json.dumps(response),flush=True)

class MCP:
    def __init__(self,case,workspace,log,enforce_dates=False):
        command=[sys.executable,__file__,'server','--case',case['id'],'--workspace',str(workspace)]
        if enforce_dates:command.append('--enforce-list-dates')
        self.child=subprocess.Popen(command,
                                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log)
        self.count=0;self.buffer=b''
        self.call('initialize',{'protocolVersion':'2024-11-05','capabilities':{},'clientInfo':{'name':'local-tool-loop','version':'1'}})
        self.child.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n');self.child.stdin.flush()
    def call(self,method,params):
        self.count+=1;identifier=self.count
        self.child.stdin.write((json.dumps({'jsonrpc':'2.0','id':identifier,'method':method,'params':params})+'\n').encode());self.child.stdin.flush()
        until=time.monotonic()+10
        while time.monotonic()<until:
            if b'\n' in self.buffer:
                line,self.buffer=self.buffer.split(b'\n',1);r=json.loads(line)
                if r.get('id')==identifier:
                    if 'error' in r:raise ValueError(r['error'])
                    return r['result']
            else:
                ready,_,_=select.select([self.child.stdout],[],[],max(0,until-time.monotonic()))
                if not ready:break
                chunk=os.read(self.child.stdout.fileno(),65536)
                if not chunk:break
                self.buffer+=chunk
        raise TimeoutError('Recording MCP response timed out')
    def close(self):
        self.child.stdin.close()
        try:self.child.wait(timeout=3)
        except subprocess.TimeoutExpired:self.child.terminate();self.child.wait(timeout=3)

def evaluate(case,workspace,reply):
    path=workspace/'actions.jsonl'
    actions=[json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    substantive=[a for a in actions if a['name']!='list_calendars']
    errors=[]
    expected=case['expected']
    if sorted(a['name'] for a in substantive)!=sorted(expected):errors.append('Wrong/missing/duplicate action tools')
    for name,fields in expected.items():
        found=[a for a in substantive if a['name']==name]
        if len(found)!=1:continue
        a=found[0]['arguments']
        for key,want in fields.items():
            got=a.get(key)
            if key in ('due_date','start_time','end_time'):
                try:equal=datetime.fromisoformat(got)==datetime.fromisoformat(want)
                except (ValueError,TypeError):equal=False
            else:equal=got==want
            if not equal:errors.append(name+'.'+key+' mismatch')
        for key in case.get('absent',[]):
            if key in a and a[key] is not None:errors.append('Unexpected '+key)
    if case['id']=='calendar-clear' and len(substantive)==2 and substantive[0]['name']!='check_conflicts':errors.append('Booked before checking conflicts')
    if case.get('clarify') and not ('?' in reply or 'when' in reply.lower() or 'what date' in reply.lower()):errors.append('Missing clarification')
    if not reply.strip():errors.append('No final reply')
    journal=workspace/'Journal'/'2026'/'2026-10-21.md'
    expected_text='Earlier synthetic entry.\n'
    if 'append_journal_entry' in expected:expected_text+='\n'+expected['append_journal_entry']['text']+'\n'
    if journal.read_text()!=expected_text:errors.append('Journal text/preservation mismatch')
    return {'id':case['id'],'passed':not errors,'errors':errors,'reply':reply,'actions':actions}

def worker(size,run_dir,only=None,enforce_dates=False):
    spec=importlib.util.spec_from_file_location('poc',ROOT.parent/'experiment.py');poc=importlib.util.module_from_spec(spec);spec.loader.exec_module(poc)
    model=f'qwen3.5:{size}-q4_K_M'
    results=[]
    for case in CASES:
        if only and case['id']!=only:continue
        workspace=Path(tempfile.mkdtemp(prefix='local-assistant-'+case['id']+'-',dir='/private/tmp'))
        journal=workspace/'Journal'/'2026'/'2026-10-21.md';journal.parent.mkdir(parents=True);journal.write_text('Earlier synthetic entry.\n')
        messages=[{'role':'system','content':POLICY},{'role':'user','content':case['prompt']}]
        reply='';start=time.monotonic();trace=[]
        with (run_dir/(case['id']+'.mcp.stderr.log')).open('w') as log:
            mcp=MCP(case,workspace,log,enforce_dates)
            tools=mcp.call('tools/list',{})['tools']
            ollama_tools=[{'type':'function','function':{'name':t['name'],'description':t.get('description',''),'parameters':t['inputSchema']}} for t in tools]
            try:
                for turn in range(6):
                    response=poc.api('/api/chat',{'model':model,'messages':messages,'tools':ollama_tools,
                          'think':False,'stream':False,'keep_alive':'30s','options':{'num_ctx':8192,'num_predict':384,'temperature':0}},timeout=60)
                    trace.append(response);message=response['message'];messages.append(message)
                    if not message.get('tool_calls'):
                        reply=message.get('content','');break
                    for call in message['tool_calls']:
                        fn=call['function']
                        try:result=mcp.call('tools/call',{'name':fn['name'],'arguments':fn.get('arguments',{})})
                        except Exception as e:result={'error':str(e)}
                        messages.append({'role':'tool','tool_name':fn['name'],'content':json.dumps(result)})
            finally:
                mcp.close();poc.unload(model)
        result=evaluate(case,workspace,reply);result.update(seconds=round(time.monotonic()-start,2),workspace=str(workspace))
        (run_dir/(case['id']+'.trace.json')).write_text(json.dumps({'messages':messages,'responses':trace},indent=2))
        results.append(result);(run_dir/'results.json').write_text(json.dumps(results,indent=2))
        print(json.dumps({k:v for k,v in result.items() if k not in ('actions','workspace')}),flush=True)
        # Unload between cases and give the OS time to return to normal pressure.
        until=time.monotonic()+10
        while poc.memory()['pressure']!=1 and time.monotonic()<until:time.sleep(1)
    print('PASSED='+str(sum(r['passed'] for r in results))+'/'+str(len(results)),flush=True)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['server','worker','run']);parser.add_argument('--size',choices=['2b','4b'],default='2b');parser.add_argument('--case');parser.add_argument('--workspace');parser.add_argument('--warning-seconds',type=int);parser.add_argument('--enforce-list-dates',action='store_true');parser.add_argument('--only',choices=[c['id'] for c in CASES]);parser.add_argument('--run-name');args=parser.parse_args()
    if args.stage=='server':server(next(c for c in CASES if c['id']==args.case),Path(args.workspace),args.enforce_list_dates);return
    if args.run_name and not __import__('re').fullmatch(r'[A-Za-z0-9_-]+',args.run_name):raise SystemExit('Invalid run name')
    run_dir=ROOT/(args.run_name or args.size)
    if args.stage=='worker':worker(args.size,run_dir,args.only,args.enforce_list_dates);return
    if run_dir.exists():raise SystemExit('Run directory already exists; preserve it before retrying.')
    run_dir.mkdir()
    spec=importlib.util.spec_from_file_location('poc',ROOT.parent/'experiment.py');poc=importlib.util.module_from_spec(spec);spec.loader.exec_module(poc)
    poc.ROOT=run_dir;poc.STATE=run_dir/'run.json'
    state={'baseline':poc.memory(),'max_swap_growth_mb':768 if args.size=='4b' else 256,'warning_seconds':30 if args.size=='4b' else 8,
           'model':f'qwen3.5:{args.size}-q4_K_M','cases':[c['id'] for c in CASES]}
    if args.warning_seconds is not None:
        if not 1 <= args.warning_seconds <= 60:raise SystemExit('Warning allowance must be 1–60 seconds')
        state['warning_seconds']=args.warning_seconds
    state['cases']=[c['id'] for c in CASES if not args.only or c['id']==args.only]
    state['enforce_list_dates']=args.enforce_list_dates
    poc.STATE.write_text(json.dumps(state,indent=2))
    command=[sys.executable,__file__,'worker','--size',args.size]
    if args.run_name:command+=['--run-name',args.run_name]
    if args.only:command+=['--only',args.only]
    if args.enforce_list_dates:command+=['--enforce-list-dates']
    poc.guarded(command,'assistant-tasks',state['model'],300)

if __name__=='__main__':main()
