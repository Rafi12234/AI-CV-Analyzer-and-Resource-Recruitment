import React,{useState,useEffect,useRef,useCallback} from 'react'
import {Camera,Mic,ShieldCheck,Maximize,Clock,CheckCircle2,AlertTriangle,Mail,Lock,RefreshCw,BookOpenCheck} from 'lucide-react'
import {api,pretty} from './api'
import {AnswerControl} from './exam-questions'
import {createTracker,faceMetrics,calibration,gazeAway} from './proctoring'
import './exam.css'

const terminal=new Set(['submitted','timed_out','review_required','withdrawn'])
const time=s=>s?new Date(s).toLocaleString():'—'
const Btn=({children,icon:Icon,kind='primary',...rest})=><button className={'btn '+kind} type="button" {...rest}>{Icon&&<Icon size={17}/>} {children}</button>
const Err=({message})=>message?<div className="alert error" role="alert">{message}</div>:null
const clock=sec=>[Math.floor(sec/3600),Math.floor(sec/60)%60,sec%60].map(n=>String(n).padStart(2,'0')).join(':')
function eventId(){return crypto.randomUUID()}

export function CandidateExam({slug}){
 const path='/exam-access/'+slug,sessionPath=path+'/session'
 const [info,setInfo]=useState(null),[stage,setStage]=useState('loading'),[email,setEmail]=useState(''),[code,setCode]=useState(''),[message,setMessage]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false)
 const [state,setState]=useState(null),[consent,setConsent]=useState(false),[devices,setDevices]=useState(false),[tracking,setTracking]=useState(false),[calibrating,setCalibrating]=useState(false),[warning,setWarning]=useState(''),[violations,setViolations]=useState(0),[remaining,setRemaining]=useState(0),[answers,setAnswers]=useState({}),[saving,setSaving]=useState(false),[showPermissions,setShowPermissions]=useState(false)
 const stream=useRef(null),tracker=useRef(null),baseline=useRef(null),video=useRef(null),running=useRef(false),stageRef=useRef('loading'),answerRef=useRef({}),savedRef=useRef('{}'),deadline=useRef(null),offset=useRef(0),savedQueue=useRef(Promise.resolve()),eventQueue=useRef(Promise.resolve()),lastReported=useRef({}),lastTelemetry=useRef(Date.now()),mounted=useRef(true),trackingLoop=useRef(null),marking=useRef(false),preflightGeneration=useRef(0),mediaReport=useRef(new Set())
 const setStep=s=>{stageRef.current=s;setStage(s)}
 function updateClock(st){
   if(st.server_now)offset.current=new Date(st.server_now).getTime()-Date.now()
   if(st.deadline_at)deadline.current=new Date(st.deadline_at).getTime()
   setRemaining(deadline.current?Math.max(0,Math.ceil((deadline.current-Date.now()-offset.current)/1000)):0)
 }
 function release(){
   running.current=false;preflightGeneration.current++
   if(trackingLoop.current)clearInterval(trackingLoop.current)
   trackingLoop.current=null
   if(stream.current){stream.current.getTracks().forEach(t=>{t.onended=null;t.onmute=null;t.stop()});stream.current=null}
   if(tracker.current){try{tracker.current.close()}catch{}tracker.current=null}
   baseline.current=null
   if(document.fullscreenElement)document.exitFullscreen().catch(()=>{})
   if(video.current)video.current.srcObject=null
 }
 function finish(st){
   if(!mounted.current)return
   running.current=false;setState(prev=>({...prev,...st}));setStep('done');release()
 }
 function installState(st,preflight=true){
   setState(st);updateClock(st);setViolations(st.technical_violations||0)
   if(terminal.has(st.attempt_status)){finish(st);return}
   if(st.answers){answerRef.current=st.answers;setAnswers(st.answers);savedRef.current=JSON.stringify(st.answers)}
   setStep(preflight?'preflight':'exam')
 }
 useEffect(()=>{
   mounted.current=true
   let active=true
   api(path+'/info').then(async x=>{
     if(!active)return;setInfo(x);try{const s=await api(sessionPath);if(active)installState(s)}catch(e){if(active){if(e.status===401)setStep('email');else{setError(e.message);setStep('email')}}}
   }).catch(e=>{if(active){setError(e.message);setStep('unavailable')}})
   return()=>{active=false;mounted.current=false;release()}
 },[slug])
 async function requestCode(e){
   e.preventDefault();setBusy(true);setError('');setMessage('')
   try{const r=await api(path+'/request-otp',{method:'POST',body:{email}});setMessage(r.message);setStep('otp')}
   catch(e){setError(e.message)}finally{setBusy(false)}
 }
 async function verify(e){
   e.preventDefault();setBusy(true);setError('')
   try{await api(path+'/verify-otp',{method:'POST',body:{email,code}});installState(await api(sessionPath))}
   catch(e){setError(e.message)}finally{setBusy(false)}
 }
 function sendEvent(kind,ms=null,ref=null){
   if(!running.current||!info?.require_proctoring)return
   const t=Date.now()
   if(!ref&&lastReported.current[kind]&&t-lastReported.current[kind]<4000)return
   lastReported.current[kind]=t
   const eventRef=ref||eventId()
   eventQueue.current=eventQueue.current.catch(()=>{}).then(async()=>{
     if(!running.current)return
     try{
       const r=await api(path+'/event',{method:'POST',body:{event_ref:eventRef,event_type:kind,duration_ms:ms}})
       if(!mounted.current)return;setViolations(r.technical_violations)
       if(terminal.has(r.attempt_status)){finish(r);return}
       if(['tab_hidden','fullscreen_exit','camera_interrupted','microphone_interrupted','navigation_attempt'].includes(kind))setWarning('Monitoring interruption detected. Return to the exam and restore required permissions. '+r.technical_violations+' of 3 warnings used.')
     }catch(e){setWarning('Monitoring connection interrupted. Reconnect to continue.');lastReported.current[kind]=0}
   })
   return eventRef
 }
 function watchMedia(s){
   for(const track of s.getTracks()){
     const kind=track.kind==='video'?'camera_interrupted':'microphone_interrupted'
     track.onended=()=>{if(!running.current)return;mediaReport.current.add(kind);setDevices(false);sendEvent(kind)}
     track.onmute=()=>{setTimeout(()=>{if(running.current&&track.muted&&track.readyState==='live'&&!mediaReport.current.has(kind)){mediaReport.current.add(kind);setDevices(false);sendEvent(kind)}},2500)}
     track.onunmute=()=>{mediaReport.current.delete(kind);if(s.getTracks().every(t=>t.readyState==='live'&&!t.muted))setDevices(true)}
   }
 }
 function startTracking(){
   if(trackingLoop.current)clearInterval(trackingLoop.current)
   const conditions={face_absent:null,multiple_faces:null,gaze_away:null}
   let last=-1
   trackingLoop.current=setInterval(()=>{
     if(!running.current||!tracker.current||!video.current||video.current.readyState<2)return
     if(video.current.currentTime===last)return;last=video.current.currentTime
     try{
       const result=tracker.current.detectForVideo(video.current,performance.now())
       const faces=result.faceLandmarks||[]
       const metrics=faces.length===1?faceMetrics(faces[0]):null
       const flags={face_absent:faces.length===0,multiple_faces:faces.length>1,gaze_away:faces.length===1&&gazeAway(metrics,baseline.current)}
       for(const [kind,flag] of Object.entries(flags)){
         if(flag){
           if(!conditions[kind])conditions[kind]={since:Date.now(),reported:false}
           const held=Date.now()-conditions[kind].since
           if(held>=3000&&!conditions[kind].reported){conditions[kind].reported=true;conditions[kind].ref=sendEvent(kind,Math.min(held,300000))}
         }else {if(conditions[kind]?.ref)sendEvent(kind,Math.min(Date.now()-conditions[kind].since,300000),conditions[kind].ref);conditions[kind]=null}
       }
     }catch{sendEvent('tracking_unavailable');setWarning('Face tracking stopped. Restore devices to continue monitoring.');setTracking(false);clearInterval(trackingLoop.current)}
   },250)
 }
 async function checkDevices(){
   if(!consent){setError('Read the rules and consent before enabling devices.');return}
   setBusy(true);setError('');setDevices(false);setTracking(false);setCalibrating(false)
   const gen=++preflightGeneration.current
   try{
     if(!navigator.mediaDevices?.getUserMedia)throw Error('Camera and microphone require HTTPS (or localhost) and a supported browser.')
     if(stream.current){stream.current.getTracks().forEach(t=>{t.onended=null;t.onmute=null;t.stop()});stream.current=null}
     if(trackingLoop.current){clearInterval(trackingLoop.current);trackingLoop.current=null}
     if(tracker.current){tracker.current.close();tracker.current=null}
     const s=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480},facingMode:'user'},audio:true})
     if(gen!==preflightGeneration.current||!mounted.current){s.getTracks().forEach(t=>t.stop());return}
     stream.current=s;mediaReport.current.clear();watchMedia(s)
     if(!video.current)throw Error('Camera preview unavailable.')
     video.current.srcObject=s;await video.current.play()
     setDevices(true);setCalibrating(true)
     const model=await createTracker()
     if(gen!==preflightGeneration.current){model.close();return}
     tracker.current=model
     const samples=[];let last=-1
     // Candidate looks at the center dot for a short, explicit calibration.
     for(let n=0;n<20;n++){
       await new Promise(r=>setTimeout(r,150))
       if(gen!==preflightGeneration.current)return
       if(video.current?.readyState>=2&&last!==video.current.currentTime){
         last=video.current.currentTime;const faces=model.detectForVideo(video.current,performance.now()).faceLandmarks||[]
         if(faces.length===1){const m=faceMetrics(faces[0]);if(m)samples.push(m)}
       }
     }
     baseline.current=calibration(samples)
     if(!baseline.current)throw Error('Face calibration could not complete. Face the camera, look at the dot and try again in good lighting.')
     setTracking(true)
     if(running.current)startTracking()
   }catch(e){if(gen===preflightGeneration.current){setError(e.message||'Unable to access camera, microphone or model.');setTracking(false);if(running.current)sendEvent('tracking_unavailable')}}
   finally{if(gen===preflightGeneration.current){setBusy(false);setCalibrating(false)}}
 }
 async function begin(){
   setBusy(true);setError('')
   try{
     if(info.require_proctoring){
       if(!devices||!tracking)throw Error('Complete the device checks.')
       if(!document.documentElement.requestFullscreen)throw Error('Fullscreen is not supported by this browser.')
       if(!document.fullscreenElement)await document.documentElement.requestFullscreen()
     }
     const st=await api(path+'/start',{method:'POST',body:{consent,camera_ready:devices,microphone_ready:devices,tracking_ready:tracking,fullscreen_ready:!!document.fullscreenElement}})
     if(terminal.has(st.attempt_status)){finish(st);return}
     installState(st,false);running.current=true;lastTelemetry.current=Date.now()
     if(info.require_proctoring)startTracking()
   }catch(e){setError(e.message||'Unable to start.');if(document.fullscreenElement)document.exitFullscreen().catch(()=>{})}
   finally{setBusy(false)}
 }
 const saveSnapshot=useCallback(()=>{
   const payload=JSON.stringify(answerRef.current)
   if(!running.current||savedRef.current===payload)return savedQueue.current
   setSaving(true)
   savedQueue.current=savedQueue.current.catch(()=>{}).then(async()=>{
     if(!running.current||savedRef.current===payload)return
     const res=await api(path+'/answers',{method:'POST',body:{answers:JSON.parse(payload)}})
     if(terminal.has(res.attempt_status)){finish(res);return}
     savedRef.current=payload;updateClock(res)
   }).catch(e=>{if(mounted.current)setWarning('Answers could not be saved. Check your connection; retries will continue.')}).finally(()=>{if(mounted.current)setSaving(false)})
   return savedQueue.current
 },[path])
 function change(qid,v){const next={...answerRef.current,[qid]:v};answerRef.current=next;setAnswers(next)}
 useEffect(()=>{
   if(stage!=='exam'&&!(stage==='preflight'&&state?.attempt_status==='in_progress'))return
   const timer=setInterval(()=>{
     updateClock({})
     if(deadline.current&&Date.now()+offset.current>=deadline.current){api(sessionPath).then(st=>terminal.has(st.attempt_status)&&finish(st)).catch(()=>setWarning('Waiting for server confirmation of the deadline.'))}
   },1000)
   const saver=setInterval(saveSnapshot,750)
   const heartbeat=setInterval(()=>api(sessionPath).then(st=>{lastTelemetry.current=Date.now();updateClock(st);if(terminal.has(st.attempt_status))finish(st)}).catch(()=>{if(Date.now()-lastTelemetry.current>20000)setWarning('Connection interrupted. Answers are saved again when connectivity returns.')}),5000)
   return()=>{clearInterval(timer);clearInterval(saver);clearInterval(heartbeat)}
 },[stage,sessionPath,saveSnapshot,state?.attempt_status])
 useEffect(()=>{
   if(stage!=='exam'||!info?.require_proctoring)return
   const visibility=()=>{if(document.hidden){sendEvent('tab_hidden');saveSnapshot()}}
   const fullscreen=()=>{if(!document.fullscreenElement)sendEvent('fullscreen_exit')}
   const nav=()=>sendEvent('navigation_attempt')
   const leave=e=>{if(running.current){e.preventDefault();e.returnValue=''}}
   const pagehide=()=>{
     if(!running.current)return
     // Keepalive is best effort; browser exit cannot be physically prevented.
     fetch('/api'+path+'/event',{method:'POST',credentials:'same-origin',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({event_ref:eventId(),event_type:'navigation_attempt'})}).catch(()=>{})
     const body=JSON.stringify({answers:answerRef.current})
     if(body.length<60000)fetch('/api'+path+'/answers',{method:'POST',credentials:'same-origin',keepalive:true,headers:{'Content-Type':'application/json'},body}).catch(()=>{})
   }
   document.addEventListener('visibilitychange',visibility);document.addEventListener('fullscreenchange',fullscreen)
   window.addEventListener('popstate',nav);window.addEventListener('beforeunload',leave);window.addEventListener('pagehide',pagehide)
   return()=>{document.removeEventListener('visibilitychange',visibility);document.removeEventListener('fullscreenchange',fullscreen);window.removeEventListener('popstate',nav);window.removeEventListener('beforeunload',leave);window.removeEventListener('pagehide',pagehide)}
 },[stage,info,path,saveSnapshot])
 async function submit(withdraw=false){
   if(marking.current||!window.confirm(withdraw?'Withdraw and submit saved answers? This ends the attempt.':'Submit your answers? You cannot change them afterward.'))return
   marking.current=true;setBusy(true);setError('')
   try{await saveSnapshot();const st=await api(path+(withdraw?'/withdraw':'/submit'),{method:'POST',body:{answers:answerRef.current}});finish(st)}
   catch(e){setError(e.message)}finally{if(mounted.current)setBusy(false);marking.current=false}
 }
 useEffect(()=>{
   if((stage==='preflight'||stage==='exam')&&stream.current&&video.current){
     video.current.srcObject=stream.current;video.current.play().catch(()=>{})
   }
 },[stage])
 const proctor=info?.require_proctoring&&(stage==='preflight'||stage==='exam')
 const mediaPanel=proctor&&<div className={'exam-camera '+(stage==='exam'?'exam-camera-live':'')}><video ref={video} muted autoPlay playsInline aria-label="Local camera preview"/>{calibrating&&<div className="calibration-dot"><div/><span>Look at the center dot</span></div>}<div className="exam-camera-caption"><span><Camera size={14}/> {devices?'Camera & microphone ready':'Device check required'}</span><span>{tracking?'Tracking ready':calibrating?'Calibrating…':'Tracking not ready'}</span></div></div>
 return <div className={'candidate-shell '+(stage==='exam'?'candidate-taking':'')}><header className="candidate-header"><div className="candidate-brand"><BookOpenCheck size={26}/><div><b>TalentMap</b><small>Candidate examination</small></div></div>{deadline.current&&(stage==='exam'||stage==='preflight')&&<div className={'exam-timer '+(remaining<60?'danger':'')}><Clock size={18}/>{clock(remaining)}</div>}{stage==='exam'&&<span className="small muted">{saving?'Saving…':'Answers autosave'}</span>}</header>
 <main className={'candidate-content '+(stage==='exam'?'wide':'')}><Err message={error}/>
 {stage==='loading'&&<div className="card form-card">Loading examination…</div>}
 {stage==='unavailable'&&<div className="card form-card"><h1>Examination unavailable</h1><p>Contact the recruitment team for a valid invitation.</p></div>}
 {['email','otp'].includes(stage)&&<div className="card candidate-auth"><div className="candidate-circle"><Lock size={25}/></div><h1>{info?.title}</h1><p className="muted">{info?.position_name} · {info?.duration_minutes} minutes</p><div className="exam-schedule"><div><b>Opens</b><span>{time(info?.opens_at)}</span></div><div><b>Closes</b><span>{time(info?.closes_at)}</span></div></div>{stage==='email'?<form onSubmit={requestCode}><label>Registered CV email<input type="email" maxLength={254} autoComplete="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="name@example.com"/></label><Btn type="submit" icon={Mail} disabled={busy}>{busy?'Sending…':'Send verification code'}</Btn></form>:<form onSubmit={verify}><p className="small muted">{message}</p><label>Six-digit verification code<input value={code} inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required onChange={e=>setCode(e.target.value.replace(/\D/g,''))}/></label><Btn type="submit" icon={Lock} disabled={busy}>{busy?'Verifying…':'Verify email'}</Btn><div className="exam-actions"><Btn kind="outline" disabled={busy} onClick={requestCode}>Resend code</Btn><Btn kind="outline" onClick={()=>{setCode('');setStep('email')}}>Change email</Btn></div></form>}</div>}
 {stage==='preflight'&&<div className="card form-card preflight"><h1>{state?.attempt_status==='in_progress'?'Resume examination':'Before you begin'}</h1><p className="muted">Welcome, {state?.candidate_name||'candidate'}. Your attempt is limited to {info.duration_minutes} minutes, within the scheduled examination window.</p><h3>{info.title}</h3>{info.instructions&&<p className="exam-instructions">{info.instructions}</p>}
 <div className="exam-rule-box"><ShieldCheck size={23}/><div><b>Examination rules & privacy</b><ul><li>The server controls the timer. Your answers are saved automatically while connected.</li>{info.require_proctoring&&<><li>Camera and microphone access and fullscreen are required. Face and approximate gaze tracking happen on your device; no video or audio recording is uploaded.</li><li>Leaving fullscreen, switching tabs or interrupted permissions can be logged. Four distinct technical rule events end the attempt for owner review. Face and gaze alerts do not automatically end the exam.</li><li>You can always leave the browser or withdraw; browser restrictions cannot physically lock your device. Contact the owner for accessibility accommodations.</li></>}</ul></div></div>
 <label className="check"><input type="checkbox" checked={consent} onChange={e=>{setConsent(e.target.checked);if(!e.target.checked){release();setDevices(false);setTracking(false)}}}/> I have read the rules and consent to this examination{info.require_proctoring?' and monitoring':''}.</label>
 {info.require_proctoring&&<><div className="device-checks"><span><Camera size={18}/> {devices?'Camera ready':'Camera required'}</span><span><Mic size={18}/> {devices?'Microphone ready':'Microphone required'}</span><span><Maximize size={18}/> Fullscreen starts with exam</span></div>{mediaPanel}<Btn kind="outline" icon={Camera} disabled={!consent||busy} onClick={checkDevices}>{busy?'Checking…':tracking?'Recheck devices and calibration':'Enable devices & calibrate'}</Btn></>}
 <Btn icon={Maximize} disabled={!consent||busy||(info.require_proctoring&&(!devices||!tracking))} onClick={begin}>{busy?'Please wait…':state?.attempt_status==='in_progress'?'Resume exam':'Start examination'}</Btn></div>}
 {stage==='exam'&&<div className="candidate-exam-layout"><div className="candidate-questions">{warning&&<div className="alert warning" role="alert"><AlertTriangle size={20}/>{warning}</div>}<div className="card form-card"><h1>{info.title}</h1><p className="muted">Answer all required questions. Your timer will continue even if the page is closed.</p></div>{(state?.questions||[]).map((q,i)=><article className="card candidate-question" key={q.id}><div className="question-label"><span>Question {i+1}{q.is_required?' *':''}</span><b>{q.marks} marks</b></div><h3>{q.question_text}</h3>{q.image_data&&<img src={q.image_data} className="exam-answer-image" alt="Question attachment"/>}<AnswerControl question={q} value={answers[q.id]} onChange={v=>change(q.id,v)} disabled={busy||remaining===0}/></article>)}<Btn icon={CheckCircle2} disabled={busy||remaining===0} onClick={()=>submit(false)}>{busy?'Submitting…':'Submit examination'}</Btn><Btn kind="outline" disabled={busy} onClick={()=>submit(true)}>Withdraw & end attempt</Btn></div><aside className="candidate-sidebar card form-card"><h3>Exam progress</h3><b>{Object.values(answers).filter(v=>v!=null&&v!==''&&(!Array.isArray(v)||v.length)).length} / {state?.questions?.length||0} answered</b>{info.require_proctoring&&<><div className="exam-rule-count"><span>Technical rule events</span><b>{violations} / 3</b></div>{mediaPanel}<Btn kind="outline" icon={Maximize} onClick={()=>document.documentElement.requestFullscreen().catch(()=>setError('Unable to restore fullscreen.'))}>Restore fullscreen</Btn><Btn kind="outline" icon={RefreshCw} disabled={busy} onClick={checkDevices}>Restore devices</Btn><p className="small muted">Face and gaze alerts are only reviewed by the owner.</p></>}</aside></div>}
 {stage==='done'&&<div className="card candidate-auth"><div className="candidate-circle"><CheckCircle2 size={30}/></div><h1>{state?.attempt_status==='review_required'?'Attempt ended for review':state?.attempt_status==='timed_out'?'Examination time ended':state?.attempt_status==='withdrawn'?'Attempt withdrawn':'Examination submitted'}</h1><p className="muted">Your saved responses have been recorded. The recruitment team will review your examination results.</p><p>Camera, microphone and fullscreen have been released.</p></div>}
 </main></div>
}
