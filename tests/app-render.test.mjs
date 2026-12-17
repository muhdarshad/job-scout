import test from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {createServer} from 'vite';
import {RANKING} from './ranking-fixture.mjs';

const customRanking = structuredClone(RANKING);
customRanking.location.tiers[0].points = 15;

test('Applications and Discover render jobs with missing company names', async () => {
  const server = await createServer({server:{middlewareMode:true}, appType:'custom'});
  try {
    const {App} = await server.ssrLoadModule('/src/App.jsx');
    const {RenderFailure} = await server.ssrLoadModule('/src/ErrorBoundary.jsx');
    const fallback = renderToStaticMarkup(React.createElement(RenderFailure,{message:'Test render error'}));
    assert.match(fallback,/Reload workspace/);
    assert.match(fallback,/Test render error/);
    const state = {jobs:[null,undefined,'','Airbus'].map((company,i) => ({key:String(i),version:1,title:'Engineer '+i,company,status:'New',first_seen:'2026-10-27T13:00:00Z'})),
      preferences:{enabled_sites:['site-a'],job_boards:['linkedin'],search_terms:['Engineer'],skills:['Python'],cleanup_archived:true,exclude_linkedin_reposts:true},sites:[{id:'site-a',name:'Example',country:'Germany',max_results:100}],
      statuses:['New','Shortlisted','Applied','Not interested','Not fit'],runs:[],schedule:{enabled:false},title_exclusions:[],
      builtin_filters:{excluded_titles:['custom title'],excluded_seniority:[],not_interested_titles:[],interested_titles:[],excluded_requirements:[],full_time_only:true},
      builtin_filter_defaults:{excluded_titles:['default title'],excluded_seniority:[],not_interested_titles:[],interested_titles:[],excluded_requirements:[],full_time_only:true},
      ranking:customRanking, ranking_defaults:RANKING, score_max:85, methodology:['Location: NRW = 15; Cities = 6.'], countries:['Germany','Austria'], preference_defaults:{}};
    for (const page of ['Applications','Discover','Sources','Settings']) {
      const html = renderToStaticMarkup(React.createElement(App,{initialData:state,initialPage:page}));
      assert.match(html,/Application Studio/);
      if(page === 'Settings') {assert.match(html,/Built-in scraper filters/);assert.match(html,/customised/);assert.match(html,/Reset to defaults/);assert.match(html,/Save settings/);assert.match(html,/Customize statuses/);assert.match(html,/Title exclusions/);assert.match(html,/Ranking methodology/);assert.match(html,/NRW = 15/);assert.match(html,/Company career portals \(CS\)/);assert.match(html,/LinkedIn &amp; Indeed \(LS\)/);assert.match(html,/Countries to search/);assert.match(html,/hours<\/span>/);assert.match(html,/at most <strong>85<\/strong>/);assert.match(html,/Posting window/);assert.match(html,/Result cap/);assert.match(html,/placeholder="No limit"/);assert.match(html,/Copy settings for GitHub Actions/);assert.match(html,/JOB_SCOUT_SETTINGS/);}
      if(page === 'Applications') assert.ok(!html.includes('Customize statuses'));
      if(page === 'Discover') {for(let i=0;i<4;i++) assert.ok(html.includes('Engineer '+i)); assert.match(html,/0–85 ranking/);}
    }
    const idle = renderToStaticMarkup(React.createElement(App,{initialData:state}));
    assert.ok(!idle.includes('stop-scrape'));
    const render = extra => renderToStaticMarkup(React.createElement(App,{initialData:{...state,...extra}}));
    const runningRun = {id:2,status:'Running',started:'2026-10-27T13:00:00Z',details:{progress:[]}};
    assert.match(render({runs:[runningRun]}),/Stop scrape/);
    assert.match(render({runs:[runningRun],stopping:true}),/disabled="" class="stop-scrape"|class="stop-scrape" disabled=""/);
    assert.match(render({runs:[runningRun],stopping:true}),/Stopping…/);
    assert.match(render({requested:true}),/Cancel queued scrape/);
    assert.ok(!render({runs:[runningRun],demo:true}).includes('stop-scrape'));
    const stoppedRun = {id:3,status:'Stopped',started:'2026-10-27T13:00:00Z',finished:'2026-10-27T13:05:00Z',details:{added:1,total:1,sites:[]}};
    assert.match(renderToStaticMarkup(React.createElement(App,{initialData:{...state,runs:[stoppedRun]},initialPage:'Sources'})),/Stopped on request/);
    const landing = renderToStaticMarkup(React.createElement(App,{initialData:state}));
    assert.match(landing,/Discover opportunities/);
    assert.match(landing,/Source/);
    for (const job of state.jobs) job.status = 'Shortlisted';
    for (const page of ['Applications','Discover']) {
      const html = renderToStaticMarkup(React.createElement(App,{initialData:state,initialPage:page}));
      assert.match(html,/Application Studio/);
      if(page === 'Applications') assert.match(html,/Engineer 0/);
    }
  } finally {await server.close();}
});
