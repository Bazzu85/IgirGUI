const fields = [
  'executable','inputs','dats','output','report_output','fixdat_output','link_mode',
  'dir_mirror','dir_dat_name','dir_dat_description','dir_letter','dir_game_subdir','single',
  'prefer_region','prefer_language','filter_region','filter_language','prefer_revision',
  'prefer_verified','prefer_good','prefer_retail','only_retail','filter_regex','filter_regex_exclude',
  'no_demo','no_beta','no_sample','no_prototype','no_unlicensed','no_bad','no_unverified',
  'merge_roms','merge_discs','exclude_disks','patch_inputs','patch_only',
  'playlist_mode','playlist_extensions','header','remove_headers','overwrite','overwrite_invalid',
  'clean_dry_run','symlink_relative','verbose'
];
const boolFields = new Set(['dir_mirror','dir_dat_name','dir_dat_description','dir_letter','single','prefer_verified','prefer_good','prefer_retail','only_retail','no_demo','no_beta','no_sample','no_prototype','no_unlicensed','no_bad','no_unverified','merge_discs','exclude_disks','patch_only','overwrite','overwrite_invalid','clean_dry_run','symlink_relative']);
const multiFields = new Set(['inputs','dats','patch_inputs','filter_regex','filter_regex_exclude']);
const $ = (id) => document.getElementById(id);
let latestConfig = {};
let logLines = [];
let source;
let currentStatus = 'idle';
let updateInProgress = false;
let datDownloadRunning = false;
let npxAvailable = null;
let prerequisitesVerified = false;
let verifiedExecutable = null;

function splitLines(value) { return value.split(/\r?\n/).map(x => x.trim()).filter(Boolean); }
async function browsePaths(button) {
  const api = window.pywebview?.api;
  if (!api) throw new Error('La selezione dal filesystem è disponibile nella finestra desktop.');
  const target = $(button.dataset.browseTarget);
  if (!target) throw new Error('Campo percorso non trovato.');
  button.disabled = true;
  try {
    const paths = await api.select_paths(
      button.dataset.browseMode,
      button.dataset.browseMultiple === 'true'
    );
    if (!paths.length) return;
    if (target instanceof HTMLTextAreaElement) {
      target.value = [...new Set([...splitLines(target.value), ...paths])].join('\n');
    } else {
      target.value = paths[0];
    }
    target.dispatchEvent(new Event('input', {bubbles:true}));
    addLog('system',`Percorso selezionato: ${paths.join(', ')}`);
  } finally {
    button.disabled = false;
  }
}
function collectConfig() {
  const config = {};
  for (const id of fields) {
    const element = $(id);
    if (boolFields.has(id)) config[id] = element.checked;
    else if (multiFields.has(id)) config[id] = splitLines(element.value);
    else config[id] = element.value;
  }
  config.verbose = Number(config.verbose || 0);
  config.commands = [...document.querySelectorAll('input[name="command"]:checked')].map(el => el.value);
  return config;
}
async function request(path, options = {}) {
  const response = await fetch(path, {headers:{'Content-Type':'application/json'}, ...options});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || `Richiesta non riuscita (${response.status})`);
  return data;
}
async function refreshPreview() {
  latestConfig = collectConfig();
  try {
    const result = await request('/api/preview', {method:'POST', body:JSON.stringify(latestConfig)});
    $('commandPreview').textContent = result.command;
    $('warnings').replaceChildren(...result.warnings.map(text => {
      const el = document.createElement('div'); el.className='warning'; el.textContent=text; return el;
    }));
    $('validation').textContent = result.warnings.some(w => w.startsWith('Anteprima:')) ? 'Comando valido · anteprima' : 'Comando pronto';
    $('validation').className = 'validation good';
    $('runButton').disabled = !prerequisitesVerified || currentStatus === 'running' || (
      npxAvailable === false && !$('executable').value.trim()
    );
  } catch (error) {
    $('commandPreview').textContent = '(completa i campi richiesti)';
    $('validation').textContent = error.message;
    $('validation').className = 'validation bad';
    $('warnings').replaceChildren();
    $('runButton').disabled = true;
  }
}
function setStatus(status, progress, returnCode) {
  currentStatus = status;
  const running = status === 'running';
  $('statusDot').classList.toggle('running', running);
  const labels = {idle:'Pronto',running:'In esecuzione',finished:'Completato',stopped:'Interrotto',error:'Errore'};
  $('runStatus').textContent = labels[status] || status;
  $('statusDetail').textContent = running ? 'Igir sta elaborando la collezione' : (returnCode === 0 ? 'Processo terminato correttamente' : status === 'error' ? 'Controlla il registro attività' : status === 'stopped' ? 'Processo arrestato' : 'Nessun processo in esecuzione');
  $('runButton').disabled = !prerequisitesVerified || running || $('validation').classList.contains('bad') || (
    npxAvailable === false && !$('executable').value.trim()
  );
  $('stopButton').disabled = !running;
  $('progressBar').style.width = `${progress ?? 0}%`;
  $('progressText').textContent = running
    ? (progress !== null && progress !== undefined ? `${progress}%` : 'In esecuzione…')
    : (status === 'finished' ? 'Completato' : 'La modalità Anteprima non esegue Igir.');
  if (updateInProgress && !running) {
    $('updateStatus').className = status === 'finished' ? 'validation good' : 'validation bad';
    $('updateStatus').textContent = status === 'finished'
      ? 'Aggiornamento completato. Verifica la versione nel registro attività.'
      : 'Aggiornamento non riuscito; consulta il registro attività.';
    updateInProgress = false;
  }
  updateExecutableHint();
}
function addLog(stream, line) {
  const entry = {stream, line, time:new Date().toLocaleTimeString()};
  logLines.push(entry);
  if (logLines.length > 5000) logLines.shift();
  const row = document.createElement('div');
  row.className = `log-line ${stream}`;
  row.dataset.stream = stream;
  const timestamp = document.createElement('span'); timestamp.className='log-time'; timestamp.textContent=entry.time;
  row.append(timestamp, document.createTextNode(line));
  row.classList.toggle('hidden', $('logFilter').value !== 'all' && $('logFilter').value !== stream);
  $('logOutput').append(row);
  $('logOutput').scrollTop = $('logOutput').scrollHeight;
  $('logCount').textContent = `${logLines.length} righe`;
}
function setDatStatus(state) {
  datDownloadRunning = state.status === 'running';
  $('datStatus').textContent = state.message || (
    state.status === 'finished' ? 'Download completato.' :
    state.status === 'error' ? 'Download non riuscito.' :
    state.status === 'stopped' ? 'Download annullato.' : 'Pronto per scaricare.'
  );
  $('datStatus').className = `validation ${state.status === 'finished' ? 'good' : state.status === 'error' ? 'bad' : ''}`;
  $('datProgressBar').style.width = `${state.progress ?? 0}%`;
  $('datProgressBar').parentElement.classList.toggle('running', datDownloadRunning);
  document.querySelectorAll('[data-dat-download]').forEach(button => {button.disabled = datDownloadRunning;});
  $('stopDatDownload').disabled = !datDownloadRunning;
  $('downloadRedump').disabled = datDownloadRunning || !$('redumpSystem').value;
}
async function loadRedumpSystems() {
  const select = $('redumpSystem');
  $('refreshRedump').disabled = true;
  select.replaceChildren(new Option('Caricamento sistemi…',''));
  try {
    const result = await request('/api/dats/redump-systems');
    select.replaceChildren(new Option('Seleziona un sistema',''));
    result.systems.forEach(system => select.add(new Option(system.name,system.slug)));
    if (!result.systems.length) throw new Error('Il catalogo Redump non contiene sistemi.');
    $('downloadRedump').disabled = datDownloadRunning;
  } catch (error) {
    select.replaceChildren(new Option('Catalogo non disponibile',''));
    $('downloadRedump').disabled = true;
    $('datHelp').textContent = `Impossibile caricare i sistemi Redump: ${error.message}`;
    addLog('stderr',`Catalogo Redump: ${error.message}`);
  } finally {
    $('refreshRedump').disabled = false;
  }
}
function connectEvents() {
  source = new EventSource('/api/events');
  source.onmessage = event => {
    const data = JSON.parse(event.data);
    if (data.type === 'status') setStatus(data.status, data.progress, data.returnCode);
    if (data.type === 'log') addLog(data.stream, data.line);
    if (data.type === 'dat_status') setDatStatus(data);
  };
  source.onerror = () => addLog('system','Connessione eventi in ripristino…');
}
async function refreshProfiles() {
  const profiles = await request('/api/profiles');
  const select = $('profileSelect');
  const selected = select.value;
  select.replaceChildren(new Option('Configurazione corrente',''));
  Object.keys(profiles).sort().forEach(name => select.add(new Option(name,name)));
  if (profiles[selected]) select.value = selected;
  $('saveProfile').disabled = !select.value;
}
function updateExecutableHint() {
  const customExecutable = Boolean($('executable').value.trim());
  $('updateIgir').disabled = customExecutable || currentStatus === 'running' || npxAvailable === false;
  $('updateIgir').textContent = customExecutable
    ? 'Aggiornamento manuale'
    : npxAvailable === false ? 'Installa Node.js per aggiornare' : 'Aggiorna Igir (npx)';
  const runtimeStatus = $('nodeRuntimeStatus');
  if (customExecutable) {
    runtimeStatus.textContent = 'Eseguibile personalizzato selezionato: Node.js/npm non è necessario.';
    runtimeStatus.className = 'validation good';
    $('installNode').hidden = true;
  } else if (npxAvailable === true) {
    runtimeStatus.textContent = 'Node.js e npx disponibili.';
    runtimeStatus.className = 'validation good';
    $('installNode').hidden = true;
  } else if (npxAvailable === false) {
    runtimeStatus.textContent = 'Node.js/npm non rilevato: npx non è disponibile.';
    runtimeStatus.className = 'validation bad';
    $('installNode').hidden = false;
  } else {
    runtimeStatus.textContent = 'Controllo disponibilità Node.js/npm…';
    runtimeStatus.className = 'validation';
    $('installNode').hidden = true;
  }
}
function lockWorkspace(message, isError = false) {
  prerequisitesVerified = false;
  verifiedExecutable = null;
  $('workspace').setAttribute('inert','');
  $('workspace').classList.add('locked');
  $('workspace').setAttribute('aria-disabled','true');
  $('profileTools').setAttribute('inert','');
  $('profileTools').setAttribute('aria-disabled','true');
  $('prerequisiteStatus').textContent = message;
  $('prerequisiteStatus').className = `validation ${isError ? 'bad' : ''}`;
  $('verifyPrerequisites').textContent = 'Verifica prerequisiti';
  $('runButton').disabled = true;
}
function unlockWorkspace(result) {
  prerequisitesVerified = true;
  verifiedExecutable = $('executable').value.trim();
  $('workspace').removeAttribute('inert');
  $('workspace').classList.remove('locked');
  $('workspace').setAttribute('aria-disabled','false');
  $('profileTools').removeAttribute('inert');
  $('profileTools').setAttribute('aria-disabled','false');
  $('prerequisiteStatus').textContent = `Igir ${result.version} verificato tramite ${result.source}. Puoi procedere con la configurazione.`;
  $('prerequisiteStatus').className = 'validation good';
  $('verifyPrerequisites').textContent = 'Verifica di nuovo';
  updateExecutableHint();
}
function handleExecutableChange() {
  updateExecutableHint();
  if (prerequisitesVerified && $('executable').value.trim() !== verifiedExecutable) {
    lockWorkspace('Eseguibile Igir modificato: verifica di nuovo i prerequisiti prima di continuare.');
  }
}
async function verifyPrerequisites() {
  const button = $('verifyPrerequisites');
  button.disabled = true;
  button.textContent = 'Verifica in corso…';
  $('prerequisiteStatus').className = 'validation';
  $('prerequisiteStatus').textContent = $('executable').value.trim()
    ? 'Verifica dell’eseguibile selezionato…'
    : 'Verifica di Node.js/npm e avvio di Igir tramite npx; il primo controllo può scaricare Igir…';
  try {
    const result = await request('/api/igir/prerequisites',{
      method:'POST',
      body:JSON.stringify({executable:$('executable').value.trim()})
    });
    if (!result.ready) throw new Error('Prerequisiti Igir non verificati.');
    if (result.source === 'npx') npxAvailable = true;
    unlockWorkspace(result);
    if (!result.remembered) {
      const message = `Verifica riuscita, ma non è stato possibile memorizzare l’eseguibile: ${result.rememberError || 'errore di scrittura'}`;
      $('prerequisiteStatus').textContent += ` ${message}`;
      addLog('stderr',message);
    }
    addLog('system',$('prerequisiteStatus').textContent);
    await refreshPreview();
  } catch (error) {
    lockWorkspace(error.message,true);
    addLog('stderr',`Verifica prerequisiti Igir: ${error.message}`);
  } finally {
    button.disabled = false;
  }
}
async function initializePrerequisites() {
  $('verifyPrerequisites').disabled = true;
  try {
    const preferences = await request('/api/igir/preferences');
    $('executable').value = preferences.executable;
  } catch (error) {
    addLog('stderr',`Preferenze prerequisiti Igir: ${error.message}`);
  }
  updateExecutableHint();
  await verifyPrerequisites();
}
function loadConfig(config) {
  const previousExecutable = $('executable').value.trim();
  for (const id of fields) {
    const el = $(id);
    if (boolFields.has(id)) el.checked = Boolean(config[id]);
    else if (multiFields.has(id)) el.value = (config[id] || []).join('\n');
    else el.value = config[id] ?? '';
  }
  const commands = new Set(config.commands || ['copy']);
  document.querySelectorAll('input[name="command"]').forEach(el => {el.checked = commands.has(el.value);});
  if ($('executable').value.trim() !== previousExecutable && prerequisitesVerified) {
    lockWorkspace('Il profilo ha cambiato eseguibile Igir: verifica di nuovo i prerequisiti prima di continuare.');
  }
  refreshPreview();
}
async function saveProfile(name) {
  name = name.trim();
  if (!name) throw new Error('Il nome del profilo non può essere vuoto.');
  await request('/api/profiles',{method:'POST',body:JSON.stringify({name,config:collectConfig()})});
  await refreshProfiles();
  $('profileSelect').value=name;
  $('saveProfile').disabled = false;
  addLog('system',`Profilo "${name}" salvato.`);
}
document.addEventListener('input', refreshPreview);
document.addEventListener('change', refreshPreview);
$('executable').addEventListener('input', handleExecutableChange);
document.querySelectorAll('.token').forEach(button => button.addEventListener('click', () => {
  const output = $('output');
  output.value += button.dataset.token;
  output.focus();
  refreshPreview();
}));
document.querySelectorAll('.browse-button').forEach(button => button.addEventListener('click', async () => {
  try {
    await browsePaths(button);
  } catch (error) {
    addLog('stderr',`Selezione percorso: ${error.message}`);
  }
}));
$('copyCommand').addEventListener('click', async () => {
  await navigator.clipboard.writeText($('commandPreview').textContent);
  addLog('system','Comando copiato negli appunti.');
});
$('previewButton').addEventListener('click', async () => {
  await refreshPreview();
  $('progressText').textContent='Anteprima generata: nessun comando è stato eseguito.';
});
$('runButton').addEventListener('click', async () => {
  if (!prerequisitesVerified) return;
  if (!confirm('Avviare il comando Igir mostrato nell’anteprima? Le operazioni move e overwrite possono modificare file.')) return;
  try {
    await request('/api/run',{method:'POST',body:JSON.stringify(collectConfig())});
  } catch (error) { addLog('stderr',error.message); }
});
$('stopButton').addEventListener('click', async () => {
  try { await request('/api/stop',{method:'POST'}); } catch (error) { addLog('stderr',error.message); }
});
$('checkIgirUpdates').addEventListener('click', async () => {
  const status = $('updateStatus');
  status.className = 'validation';
  status.textContent = 'Controllo della release su npm…';
  $('checkIgirUpdates').disabled = true;
  try {
    const result = await request('/api/igir/update-check', {
      method:'POST',
      body:JSON.stringify({executable:$('executable').value.trim()})
    });
    status.className = 'validation good';
    if (result.managedByNpx) {
      status.textContent = `Versione più recente pubblicata: ${result.latest}. npx userà igir@latest quando avvii un comando; premi Aggiorna per scaricarla e verificarla ora.`;
      $('updateHelp').textContent = 'La versione gestita da npx non è installata in modo globale; l’aggiornamento scarica la release latest nella cache npm.';
    } else {
      const current = result.current;
      const isCurrent = current === result.latest;
      status.textContent = isCurrent
        ? `Igir ${current} è aggiornato (release npm ${result.latest}).`
        : `Eseguibile selezionato: ${current}. Release npm più recente: ${result.latest}.`;
      status.className = isCurrent ? 'validation good' : 'validation bad';
      $('updateHelp').textContent = 'Aggiorna il binario personalizzato con il metodo usato per installarlo; la GUI non lo sostituisce.';
    }
    addLog('system',status.textContent);
  } catch (error) {
    status.className = 'validation bad';
    status.textContent = error.message;
    addLog('stderr',`Controllo aggiornamenti Igir: ${error.message}`);
  } finally {
    $('checkIgirUpdates').disabled = false;
  }
});
$('verifyPrerequisites').addEventListener('click', verifyPrerequisites);
$('updateIgir').addEventListener('click', async () => {
  if ($('executable').value.trim()) return;
  if (!confirm('Scaricare/aggiornare Igir latest nella cache npx? Il comando non modifica i ROM.')) return;
  try {
    updateInProgress = true;
    $('updateIgir').disabled = true;
    $('updateStatus').className = 'validation';
    $('updateStatus').textContent = 'Avvio npx per scaricare e verificare igir@latest…';
    await request('/api/igir/update',{method:'POST',body:JSON.stringify({executable:''})});
  } catch (error) {
    updateInProgress = false;
    $('updateStatus').className = 'validation bad';
    $('updateStatus').textContent = error.message;
    addLog('stderr',`Aggiornamento Igir: ${error.message}`);
    updateExecutableHint();
  }
});
$('installNode').addEventListener('click', async () => {
  try {
    await request('/api/igir/install-node',{method:'POST'});
    addLog('system','Aperta la pagina ufficiale per scaricare Node.js LTS. Dopo l’installazione chiudi e riapri Igir GUI.');
  } catch (error) {
    $('nodeRuntimeStatus').textContent = error.message;
    $('nodeRuntimeStatus').className = 'validation bad';
    addLog('stderr',`Apertura download Node.js: ${error.message}`);
  }
});
$('openNoIntro').addEventListener('click', async () => {
  try {
    await request('/api/dats/open-no-intro',{method:'POST'});
    addLog('system','Aperto DAT-o-MATIC nel browser. Accetta i termini sul sito e salva il DAT P/C XML nella cartella No-Intro indicata.');
  } catch (error) {
    $('datHelp').textContent = error.message;
    addLog('stderr',`Apertura DAT-o-MATIC: ${error.message}`);
  }
});
document.querySelectorAll('[data-dat-download]').forEach(button => button.addEventListener('click', async () => {
  try {
    const result = await request('/api/dats/download',{
      method:'POST',
      body:JSON.stringify({provider:button.dataset.datDownload})
    });
    setDatStatus(result);
  } catch (error) {
    $('datStatus').textContent = error.message;
    $('datStatus').className = 'validation bad';
    addLog('stderr',`Download DAT: ${error.message}`);
  }
}));
$('downloadRedump').addEventListener('click', async () => {
  try {
    const result = await request('/api/dats/download',{
      method:'POST',
      body:JSON.stringify({provider:'redump',system:$('redumpSystem').value})
    });
    setDatStatus(result);
  } catch (error) {
    $('datStatus').textContent = error.message;
    $('datStatus').className = 'validation bad';
    addLog('stderr',`Download DAT Redump: ${error.message}`);
  }
});
$('stopDatDownload').addEventListener('click', async () => {
  try {
    setDatStatus(await request('/api/dats/stop',{method:'POST'}));
  } catch (error) {
    addLog('stderr',`Annullamento download DAT: ${error.message}`);
  }
});
$('redumpSystem').addEventListener('change', () => {
  $('downloadRedump').disabled = datDownloadRunning || !$('redumpSystem').value;
});
$('refreshRedump').addEventListener('click', loadRedumpSystems);
$('useDatFolder').addEventListener('click', async () => {
  try {
    const result = await request('/api/dats');
    const paths = splitLines($('dats').value);
    if (!paths.includes(result.directory)) {
      $('dats').value = [...paths,result.directory].join('\n');
      refreshPreview();
    }
    addLog('system',`Cartella DAT aggiunta alla configurazione: ${result.directory}`);
  } catch (error) {
    addLog('stderr',`Cartella DAT: ${error.message}`);
  }
});
$('profileSelect').addEventListener('change', async () => {
  $('saveProfile').disabled = !$('profileSelect').value;
});
$('loadProfile').addEventListener('click', async () => {
  const name=$('profileSelect').value;if(!name)return addLog('system','Seleziona un profilo.');
  try { const profiles=await request('/api/profiles');loadConfig(profiles[name]);addLog('system',`Profilo "${name}" caricato.`); } catch(e){addLog('stderr',e.message);}
});
$('saveProfile').addEventListener('click', async () => {
  const name=$('profileSelect').value;
  if(!name)return addLog('system','Seleziona un profilo da sovrascrivere oppure usa "Salva con nome".');
  try{await saveProfile(name);}catch(e){addLog('stderr',e.message);}
});
$('saveProfileAs').addEventListener('click', async () => {
  const current=$('profileSelect').value;
  const defaultName=current ? `${current} (copia)` : 'Nuovo profilo';
  const name=prompt('Nome del nuovo profilo:',defaultName);
  if(name===null)return;
  try {
    const normalizedName=name.trim();
    if(!normalizedName)throw new Error('Il nome del profilo non può essere vuoto.');
    const profiles=await request('/api/profiles');
    if(Object.hasOwn(profiles,normalizedName) && !confirm(`Il profilo "${normalizedName}" esiste già. Vuoi sovrascriverlo?`))return;
    await saveProfile(normalizedName);
  } catch(e) {
    addLog('stderr',e.message);
  }
});
$('duplicateProfile').addEventListener('click', async () => {
  const name=$('profileSelect').value;if(!name)return addLog('system','Seleziona un profilo da duplicare.');
  const copyName=prompt('Nome della copia:',`${name} (copia)`);if(copyName===null)return;
  try {const all=await request('/api/profiles');if(!all[name])throw new Error('Profilo non trovato.');await request('/api/profiles',{method:'POST',body:JSON.stringify({name:copyName,config:all[name]})});await refreshProfiles();$('profileSelect').value=copyName;addLog('system',`Profilo duplicato come "${copyName}".`);}catch(e){addLog('stderr',e.message);}
});
$('deleteProfile').addEventListener('click', async () => {
  const name=$('profileSelect').value;if(!name)return addLog('system','Seleziona un profilo da eliminare.');
  if(!confirm(`Eliminare il profilo "${name}"?`))return;
  try{await request(`/api/profiles/${encodeURIComponent(name)}`,{method:'DELETE'});await refreshProfiles();addLog('system',`Profilo "${name}" eliminato.`);}catch(e){addLog('stderr',e.message);}
});
$('logFilter').addEventListener('change', () => document.querySelectorAll('.log-line').forEach(row => row.classList.toggle('hidden',$('logFilter').value!=='all'&&$('logFilter').value!==row.dataset.stream)));
$('clearLog').addEventListener('click', () => {$('logOutput').replaceChildren();logLines=[];$('logCount').textContent='0 righe';});
$('downloadLog').addEventListener('click', () => {
  const content=logLines.map(row=>`[${row.time}] [${row.stream}] ${row.line}`).join('\n');
  const link=document.createElement('a');link.href=URL.createObjectURL(new Blob([content],{type:'text/plain'}));link.download='igir-gui.log';link.click();URL.revokeObjectURL(link.href);
});
$('logLevel').addEventListener('change', async () => {
  try {
    const result = await request('/api/logging', {
      method:'POST',
      body:JSON.stringify({level:$('logLevel').value})
    });
    addLog('system',`Livello log backend impostato su ${result.level}.`);
  } catch (error) {
    addLog('stderr',`Modifica livello log: ${error.message}`);
  }
});
$('exportDebugLogs').addEventListener('click', async () => {
  try {
    const response = await fetch('/api/logs/export');
    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.detail || `Richiesta non riuscita (${response.status})`);
    }
    const link=document.createElement('a');
    link.href=URL.createObjectURL(await response.blob());
    link.download='igir-gui-diagnostics.zip';
    link.click();
    URL.revokeObjectURL(link.href);
    addLog('system','Bundle diagnostico scaricato.');
  } catch (error) {
    addLog('stderr',`Esportazione log: ${error.message}`);
  }
});
request('/api/logging').then(settings => {
  $('logLevel').value = settings.level;
  $('logFileLocation').textContent = `File: ${settings.file}`;
}).catch(error => addLog('stderr',`Configurazione log: ${error.message}`));
request('/api/igir/runtime').then(runtime => {
  npxAvailable = runtime.available;
  updateExecutableHint();
  refreshPreview();
}).catch(error => {
  npxAvailable = false;
  updateExecutableHint();
  if (!$('executable').value.trim()) {
    $('nodeRuntimeStatus').textContent = `Impossibile verificare Node.js/npm: ${error.message}`;
  }
  refreshPreview();
});
request('/api/dats').then(result => {
  $('datLocation').textContent = `Cartella DATs: ${result.directory}`;
  setDatStatus(result.status);
}).catch(error => {
  $('datLocation').textContent = `Cartella DAT non disponibile: ${error.message}`;
  addLog('stderr',`Configurazione DAT: ${error.message}`);
});
loadRedumpSystems();
refreshPreview();
connectEvents();
refreshProfiles().catch(error=>addLog('stderr',error.message));
request('/api/status').then(state=>setStatus(state.status,state.progress)).catch(error=>addLog('stderr',error.message));
updateExecutableHint();
initializePrerequisites();
