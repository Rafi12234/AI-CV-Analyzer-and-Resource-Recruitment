import React from 'react'
export const questionTypes=[
 ['yes_no','Yes / No'],['single','Multiple choice'],['multiple','Checkboxes (multiple selection)'],['dropdown','Dropdown'],
 ['short','Short answer'],['descriptive','Descriptive answer'],['scale','Linear scale / rating'],['number','Number'],
 ['date','Date'],['time','Time'],['single_grid','Multiple choice grid'],['multiple_grid','Checkbox grid']
]
export const questionLabel=t=>questionTypes.find(x=>x[0]===t)?.[1]||t
export const choiceTypes=new Set(['yes_no','single','multiple','dropdown','scale','single_grid','multiple_grid'])
export const gridTypes=new Set(['single_grid','multiple_grid'])
export const defaultOptions=t=>t==='yes_no'?['Yes','No']:t==='scale'?['1','2','3','4','5']:choiceTypes.has(t)?['Option 1','Option 2']:[]

export function AnswerControl({question:q,value,onChange,disabled=false}){
 const options=q.question_type==='yes_no'?['Yes','No']:(q.options||[]).filter(Boolean)
 const type=q.question_type
 if(type==='dropdown')return <select disabled={disabled} value={typeof value==='string'?value:''} onChange={e=>onChange(e.target.value||null)}><option value="">Select an answer</option>{options.map((o,i)=><option key={i} value={o}>{o}</option>)}</select>
 if(gridTypes.has(type))return <div className="table-wrap"><table className="exam-grid-answer"><thead><tr><th>Item</th>{options.map((o,i)=><th key={i}>{o}</th>)}</tr></thead><tbody>{(q.grid_rows||[]).filter(Boolean).map((r,i)=><tr key={i}><th>{r}</th>{options.map((o,j)=><td key={j}><input aria-label={r+': '+o} disabled={disabled} type={type==='single_grid'?'radio':'checkbox'} name={'grid-'+(q.id||q.clientId)+'-'+i} checked={type==='single_grid'?value?.[r]===o:(value?.[r]||[]).includes(o)} onChange={e=>{const old=value&&typeof value==='object'&&!Array.isArray(value)?value:{};const current=old[r]||[];onChange({...old,[r]:type==='single_grid'?o:e.target.checked?[...current,o]:current.filter(x=>x!==o)})}}/></td>)}</tr>)}</tbody></table></div>
 if(choiceTypes.has(type))return <div className={'question-options '+(type==='scale'?'scale-options':'')}>{options.map((o,i)=><label className="option-choice" key={i}><input type={type==='multiple'?'checkbox':'radio'} disabled={disabled} name={'q-'+(q.id||q.clientId)} checked={type==='multiple'?(Array.isArray(value)&&value.includes(o)):value===o} onChange={e=>{const old=Array.isArray(value)?value:[];onChange(type==='multiple'?(e.target.checked?[...old,o]:old.filter(x=>x!==o)):o)}}/><span>{o}</span></label>)}</div>
 if(type==='descriptive')return <textarea disabled={disabled} rows={6} maxLength={10000} placeholder="Write your answer…" value={value??''} onChange={e=>onChange(e.target.value)}/>
 return <input disabled={disabled} type={['number','date','time'].includes(type)?type:'text'} step={type==='number'?'any':undefined} maxLength={type==='short'?10000:undefined} placeholder="Your answer" value={value??''} onChange={e=>onChange(e.target.value)}/>
}
