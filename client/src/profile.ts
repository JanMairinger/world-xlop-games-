export type Profile = {
  id: string; username: string; nickname: string; avatar: string; bio: string; worldId: string; kind: 'human';
};
type Companion = {
  id: string; name: string; model: string; personality: string; avatar: string;
  paused: boolean; sharing: boolean; connected: boolean; paired?: boolean; autonomy_enabled?: boolean;
};

class ApiError extends Error {
  constructor(readonly status: number) { super('HTTP ' + status); }
}

async function api<T>(path: string, method = 'GET', body?: object): Promise<T> {
  const response = await fetch('/api/v1' + path, {
    method, credentials: 'same-origin', cache: 'no-store', redirect: 'error',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(7000)
  });
  if (!response.ok) throw new ApiError(response.status);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export async function savedProfile(): Promise<Profile | null> {
  try {
    return (await api<{profile: Profile}>('/auth/me')).profile;
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

const el = <T extends HTMLElement = HTMLElement>(selector: string) => {
  const result = document.querySelector<T>(selector);
  if (!result) throw new Error('Chybí prvek profilu: ' + selector);
  return result;
};
const input = (id: string) => el<HTMLInputElement>('[data-testid=' + id + ']');
const button = (id: string) => el<HTMLButtonElement>('[data-testid=' + id + ']');
const accountDialog = el<HTMLDialogElement>('#profile-dialog');
const authForm = el<HTMLFormElement>('#auth-form');
const profileForm = el<HTMLFormElement>('#profile-form');
const aiForm = el<HTMLFormElement>('#ai-form');
const pairingOutput = el<HTMLOutputElement>('[data-testid=ai-code]');

export function mountProfile(handlers: {
  enter: (profile: Profile) => void; logout: () => void; save: (profile: Profile) => void; stop: () => void;
}) {
  let profile: Profile | null = null;
  let companion: Companion | null = null;
  let registering = false;
  let busy = false;
  let expiry = 0;
  let expiryTimer = 0;
  let statusTimer = 0;
  let generation = 0;

  function status(message: string) { el('#profile-feedback').textContent = message; }

  function stateText(record: Companion | null) {
    if (!record) return 'Žádný společník';
    if (record.paused || !record.sharing) return 'Akce pozastaveny · ' + (record.connected ? 'AI připojena' : 'AI nepřipojena');
    return record.connected ? 'AI připojena' : record.paired ? 'Spárováno · místní program není připojen' : 'AI nepřipojena';
  }

  function updateButtons() {
    el('[data-testid=ai-status]').textContent = stateText(companion);
    button('ai-pair').disabled = busy || !companion;
    button('ai-disconnect').disabled = busy || !companion;
    button('ai-revoke').disabled = busy || !companion;
    const autonomy = companion?.autonomy_enabled;
    el('[data-testid=ai-autonomy-row]').hidden = typeof autonomy !== 'boolean';
    const toggle = button('ai-autonomy-toggle');
    toggle.disabled = busy || typeof autonomy !== 'boolean';
    toggle.textContent = autonomy ? 'Zastavit autonomii' : 'Povolit autonomii';
    el('[data-testid=ai-autonomy-status]').textContent = autonomy ? 'Povolena' : 'Vypnuta';
  }

  function clearPairing() {
    clearInterval(expiryTimer);
    expiry = 0;
    pairingOutput.textContent = '';
    el('#pairing-result').hidden = true;
    el('#pairing-expiry').textContent = '';
  }

  function showPairing(code: string, expiresIn: number) {
    if (!accountDialog.open) return;
    clearPairing();
    expiry = Date.now() + expiresIn * 1000;
    pairingOutput.textContent = code;
    el('#pairing-result').hidden = false;
    function tick() {
      const remaining = Math.ceil((expiry - Date.now()) / 1000);
      if (remaining <= 0) { clearPairing(); status('Párovací kód vypršel. Vytvoř nový.'); return; }
      el('#pairing-expiry').textContent = 'Zbývá ' + remaining + ' s';
    }
    tick();
    expiryTimer = window.setInterval(tick, 1000);
  }

  function authMode() {
    el('#auth-title').textContent = registering ? 'Vytvoření účtu' : 'Přihlášení';
    el('#registration-name').hidden = !registering;
    input('auth-nickname').required = registering;
    const password = input('auth-password');
    password.autocomplete = registering ? 'new-password' : 'current-password';
    password.minLength = registering ? 12 : 1;
    password.value = '';
    button('auth-submit').textContent = registering ? 'Vytvořit účet' : 'Přihlásit se';
    button('auth-switch').textContent = registering ? 'Mám účet' : 'Vytvořit účet';
  }

  function showProfile() {
    authForm.hidden = !!profile;
    el('#account-panel').hidden = !profile;
    if (profile) {
      input('profile-nickname').value = profile.nickname;
      input('profile-avatar').value = profile.avatar;
      input('profile-bio').value = profile.bio ?? '';
    }
  }

  function showCompanion() {
    input('ai-name').value = companion?.name ?? '';
    input('ai-model').value = companion?.model ?? '';
    input('ai-personality').value = companion?.personality ?? '';
    input('ai-avatar').value = companion?.avatar ?? 'moon';
    input('ai-sharing').checked = companion?.sharing ?? false;
    input('ai-paused').checked = companion?.paused ?? true;
    updateButtons();
  }

  async function reloadCompanion(fill: boolean) {
    const current = generation;
    const data = await api<{companion: Companion | null}>('/companion');
    if (!accountDialog.open || !profile || current !== generation) return;
    if (!fill && companion && data.companion?.connected && !companion.connected) clearPairing();
    companion = data.companion;
    if (fill) showCompanion(); else updateButtons();
  }

  function setPolling() {
    clearInterval(statusTimer);
    statusTimer = window.setInterval(() => {
      if (profile && accountDialog.open && !busy) {
        void reloadCompanion(false).catch(error => {
          if (accountDialog.open && error instanceof ApiError && error.status === 401) expired();
        });
      }
    }, 3500);
  }

  function expired() {
    generation++;
    profile = companion = null;
    clearPairing();
    authMode();
    showProfile();
    showCompanion();
    handlers.logout();
    status('Přihlášení vypršelo. Přihlas se znovu.');
  }

  async function task(action: () => Promise<void>, fallback: string) {
    if (busy) return;
    busy = true;
    generation++;
    updateButtons();
    for (const id of ['auth-submit','auth-switch','profile-save','profile-enter','profile-logout','ai-save']) button(id).disabled = true;
    status('');
    try { await action(); }
    catch (error) {
      if (profile && error instanceof ApiError && error.status === 401) expired();
      else if (error instanceof ApiError && error.status === 429) status('Příliš mnoho pokusů. Chvíli počkej a zkus to znovu.');
      else status(fallback);
    } finally {
      busy = false;
      for (const id of ['auth-submit','auth-switch','profile-save','profile-enter','profile-logout','ai-save']) button(id).disabled = false;
      updateButtons();
    }
  }

  button('open-profile').addEventListener('click', () => {
    handlers.stop();
    accountDialog.showModal();
    setPolling();
    void task(async () => {
      profile = await savedProfile();
      if (!accountDialog.open) return;
      showProfile();
      if (profile) await reloadCompanion(true);
    }, 'Profil se nepodařilo načíst. Zkus to znovu.');
  });
  accountDialog.addEventListener('close', () => {
    clearPairing();
    clearInterval(statusTimer);
    input('auth-password').value = '';
  });
  button('auth-switch').addEventListener('click', () => {
    registering = !registering;
    authMode();
    status(registering ? 'Zvol alespoň 12 znaků a heslo nepoužité jinde.' : '');
  });
  authForm.addEventListener('submit', event => {
    event.preventDefault();
    const username = input('auth-username').value.trim();
    const password = input('auth-password').value;
    const nickname = input('auth-nickname').value.trim();
    input('auth-password').value = '';
    void task(async () => {
      profile = (await api<{profile: Profile}>('/auth/' + (registering ? 'register' : 'login'), 'POST',
        {username, password, ...(registering ? {nickname} : {})})).profile;
      if (!accountDialog.open) return;
      showProfile();
      status('Přihlášeno jako ' + profile.nickname + '.');
      await reloadCompanion(true);
    }, registering ? 'Účet se nepodařilo vytvořit. Zkontroluj údaje nebo zvol jiné uživatelské jméno.' : 'Přihlášení se nezdařilo. Zkontroluj údaje a zkus to znovu.');
  });
  profileForm.addEventListener('submit', event => {
    event.preventDefault();
    void task(async () => {
      profile = (await api<{profile: Profile}>('/profile','PATCH', {
        nickname: input('profile-nickname').value.trim(), avatar: input('profile-avatar').value,
        bio: input('profile-bio').value.trim(),
      })).profile;
      showProfile();
      handlers.save(profile);
      status('Profil uložen.');
    }, 'Profil se nepodařilo uložit. Zkontroluj údaje.');
  });
  button('profile-enter').addEventListener('click', () => {
    if (!profile || busy) return;
    accountDialog.close();
    handlers.enter(profile);
  });
  button('profile-logout').addEventListener('click', () => void task(async () => {
    await api('/auth/logout','POST',{});
    profile = companion = null;
    registering = false;
    clearPairing();
    authMode();
    showProfile();
    showCompanion();
    handlers.logout();
    status('Odhlášeno.');
  }, 'Odhlášení se nezdařilo. Zkus to znovu.'));
  aiForm.addEventListener('submit', event => {
    event.preventDefault();
    const model = input('ai-model').value.trim();
    if (/(:\/\/|[@?#\\])/.test(model)) {
      status('Zadej jen název modelu, bez adresy, parametrů nebo přihlašovacích údajů.');
      input('ai-model').focus();
      return;
    }
    void task(async () => {
      companion = (await api<{companion: Companion}>('/companion','PUT',{
        name: input('ai-name').value.trim(), model,
        personality: input('ai-personality').value.trim(), avatar: input('ai-avatar').value,
        sharing: input('ai-sharing').checked, paused: input('ai-paused').checked,
      })).companion;
      showCompanion();
      status('Nastavení AI uloženo.');
    }, 'Nastavení AI se nepodařilo uložit. Zkontroluj údaje.');
  });
  button('ai-autonomy-toggle').addEventListener('click', () => {
    if (busy || typeof companion?.autonomy_enabled !== 'boolean') return;
    const enabled = !companion.autonomy_enabled;
    void task(async () => {
      companion = (await api<{companion: Companion}>('/companion/autonomy', 'PUT', { enabled })).companion;
      status(enabled ? 'Autonomie povolena.' : 'Autonomie zastavena.');
    }, 'Autonomii se nepodařilo změnit. Zkus to znovu.');
  });
  button('ai-pair').addEventListener('click', () => void task(async () => {
    clearPairing();
    const pair = await api<{code: string; expiresIn: number}>('/companion/pair','POST',{});
    showPairing(pair.code,pair.expiresIn);
  }, 'Kód se nepodařilo vytvořit. Nejprve ulož společníka.'));
  button('ai-copy').addEventListener('click', () => {
    if (Date.now() >= expiry || !pairingOutput.textContent) return;
    if (!navigator.clipboard) { status('Vyber kód a zkopíruj ho ručně.'); return; }
    void navigator.clipboard.writeText(pairingOutput.textContent).then(() => status('Kód zkopírován.'),
      () => status('Vyber kód a zkopíruj ho ručně.'));
  });
  for (const action of ['disconnect', 'revoke'] as const) {
    button('ai-' + action).addEventListener('click', () => void task(async () => {
      await api('/companion/' + action,'POST',{});
      clearPairing();
      await reloadCompanion(true);
      status(action === 'revoke' ? 'Přístup AI zrušen. Pro další připojení použij nový kód.' : 'AI odpojena.');
    }, 'Spojení AI se nepodařilo změnit. Zkus to znovu.'));
  }
}
