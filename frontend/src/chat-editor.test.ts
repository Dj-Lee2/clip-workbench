import { describe, expect, it } from 'vitest';
import { contextSnapshot, patchDraft, sameContext } from './chat-editor';
import type { Draft, Preset } from './types';
const preset: Preset = {id:'fixture',name:'fixture',description:'',background:'#ffffff',title_color:'#000000',caption_color:'#ffffff',accent:'#112233',caption_y:.78,font_size:36,fit:'contain'};
const draft: Draft = {reference:null,asset:null,demo:false,project_name:'',title:'old',script:'original',start:'0',end:'',preset_id:'fixture',mute_original:false,tts_mode:'none',voice_id:''};
describe('editor proposal safety',()=>{
 it('strips preset identity from the strict external API context',()=>{const context=contextSnapshot(preset,draft)!; expect(context.preset).not.toHaveProperty('id');expect(context.end).toBeNull();expect(context.asset_id).toBeNull();});
 it('rejects every independently changed submitted draft field',()=>{const context=contextSnapshot(preset,draft)!;for(const patch of [{title:'new'},{script:'new'},{project_name:'new'},{start:'1'},{end:'2'},{mute_original:true}]) expect(sameContext(contextSnapshot(preset,{...draft,...patch}),context)).toBe(false);});
 it('rejects a changed style and preserves key-order independent equality',()=>{const context=contextSnapshot(preset,draft)!;expect(sameContext(contextSnapshot({...preset,font_size:48},draft),context)).toBe(false);expect(sameContext({...context,preset:{...context.preset}},context)).toBe(true);});
 it('applies draft fields without replacing media, preset selection, or voice state',()=>{expect(patchDraft(draft,{title:'new',start:1,end:2,mute_original:true})).toEqual({...draft,title:'new',start:'1',end:'2',mute_original:true});});
});
