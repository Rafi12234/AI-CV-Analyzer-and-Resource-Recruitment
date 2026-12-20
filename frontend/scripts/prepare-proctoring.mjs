import {mkdir,readFile,writeFile,cp} from 'node:fs/promises'
import {createHash} from 'node:crypto'
import {resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
const root=fileURLToPath(new URL('../',import.meta.url))
const dest=resolve(root,'public/proctoring')
const model=resolve(dest,'face_landmarker.task')
const expected='64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff'
const hash=b=>createHash('sha256').update(b).digest('hex')
await mkdir(dest,{recursive:true})
await cp(resolve(root,'node_modules/@mediapipe/tasks-vision/wasm'),resolve(dest,'wasm'),{recursive:true})
let content=await readFile(model).catch(()=>null)
if(!content||hash(content)!==expected){
  const r=await fetch('https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task',{signal:AbortSignal.timeout(60000)})
  if(!r.ok)throw new Error('Unable to fetch the pinned MediaPipe face detection model.')
  content=Buffer.from(await r.arrayBuffer())
  if(hash(content)!==expected)throw new Error('MediaPipe model checksum mismatch.')
  await writeFile(model,content)
}
console.log('Verified local MediaPipe model and WebAssembly runtime.')
