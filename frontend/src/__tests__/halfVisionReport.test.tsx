import React from 'react';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { afterEach, test, expect } from 'vitest';
import { HalfVisionReport, type HalfReport } from '../report/HalfVisionReport';
afterEach(cleanup);
test('separates observed scenes from excluded footage and shows measurement limits',()=>{
 const report:HalfReport={schema:'tactix.half/1',match:'A-B',team:'A',half:'first',sampling_fps:1,limitations:['미터 측정 불가'],chunks:[{source_index:0,start_sec:0,end_sec:30,provider:'gemini',model:'test',scenes:[{start_sec:0,end_sec:15,state:'in_play',phase:'attack',third:'first',structure:'후방 두 선수 관측',height:'퍼스트 서드',observation:'패스 연결 확인',uncertainty:'반대편은 보이지 않음',evidence_seconds:[1,3]},{start_sec:15,end_sec:30,state:'replay',phase:null,third:null,structure:'',height:'',observation:'반복 장면',uncertainty:'',evidence_seconds:[15]}]}]};
 render(<HalfVisionReport report={report}/>);
 expect(screen.getByText('패스 연결 확인')).toBeInTheDocument();expect(screen.queryByText('반복 장면')).not.toBeInTheDocument();
 expect(screen.getByText('미터 측정 불가')).toBeInTheDocument();
 fireEvent.click(screen.getByRole('checkbox'));expect(screen.getByText('반복 장면')).toBeInTheDocument();
});
