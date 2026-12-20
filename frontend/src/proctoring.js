// MediaPipe facial landmarks run entirely on this browser. No camera frames,
// audio samples, face geometry or biometric templates are transmitted.
export async function createTracker(){
 const {FilesetResolver,FaceLandmarker}=await import('@mediapipe/tasks-vision')
 const files=await FilesetResolver.forVisionTasks('/proctoring/wasm')
 return FaceLandmarker.createFromOptions(files,{baseOptions:{modelAssetPath:'/proctoring/face_landmarker.task',delegate:'CPU'},
  runningMode:'VIDEO',numFaces:2,minFaceDetectionConfidence:.65,minFacePresenceConfidence:.65,minTrackingConfidence:.6})
}
const ratio=(v,a,b)=>Math.abs(b-a)>.0001?(v-Math.min(a,b))/Math.abs(b-a):null
function eye(l,iris,inner,outer,upper,lower){
 const a=l[inner],b=l[outer],top=l[upper],bottom=l[lower],p=l[iris]
 if(!a||!b||!top||!bottom||!p||Math.abs(top.y-bottom.y)<Math.abs(a.x-b.x)*.10)return null // blink/low confidence
 return [ratio(p.x,a.x,b.x),ratio(p.y,top.y,bottom.y)]
}
export function faceMetrics(l){
 if(l?.length<478)return null
 const a=eye(l,468,33,133,159,145),b=eye(l,473,362,263,386,374)
 if(!a||!b||a.includes(null)||b.includes(null))return null
 const head=ratio(l[1].x,l[234].x,l[454].x)
 if(head==null)return null
 return [(a[0]+b[0])/2,(a[1]+b[1])/2,head]
}
const median=a=>[...a].sort((x,y)=>x-y)[Math.floor(a.length/2)]
export function calibration(samples){
 if(samples.length<6)return null
 return [0,1,2].map(i=>median(samples.map(s=>s[i])))
}
export function gazeAway(metrics,base){
 // Coarse, calibrated attention signal only; thresholds deliberately
 // tolerate normal reading, blinking and small pose changes.
 return !!metrics&&!!base&&(Math.abs(metrics[0]-base[0])>.23||Math.abs(metrics[1]-base[1])>.38||Math.abs(metrics[2]-base[2])>.16)
}
