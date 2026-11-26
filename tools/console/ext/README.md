# Console extensions

A feature lives in its own files here; the console loads them at start. Removing the files removes the feature.

## Server: `ext/<name>.py`

```python
SRV = None                       # the server module (helpers: read_task, ws_of, can_see, is_admin, slug_of, jload, jupdate,
def init(srv):                   #   start_job, endpoints_for, endpoint_url, sandbox_cfg, mm, HOME, MM_HOME, WORKSPACES, SANDBOX,
    global SRV; SRV = srv        #   KITRUNS, apps_for, ai_cfg, aiconvert, ...)

def my_handler(h, user, m, q):   # h: request handler (h.body() -> parsed JSON), m: regex match, q: query dict
    return 200, {"ok": True}     # (code, body[, content_type[, headers]]); raise ValueError(msg) -> 400

ROUTES = [("GET", r"^/api/x/mything/([a-z0-9-]+)$", my_handler)]
```

Rules: routes under `/api/x/<feature>/...`; every handler checks access (`SRV.can_see(user, task)`, `SRV.is_admin(user)`);
nothing outside the feature's own files is edited; long work runs in a thread or via `SRV.start_job`; state lives in
`SRV.HOME/x-<feature>/` or in the task workspace under `x-<feature>/`.

## Browser: `ext/<name>.js`

Loaded after sign-in, in file-name order. Helpers from the console are global: `api, esc, kv, chip, toast, modal,
closeModal, confirmModal, grid, view, me, pollTimer, task, route`.

```js
MMX.nav.push({sec: "Migrate", href: "#/program", key: "program", label: "Program summary"});   // menu item
MMX.pages.program = (arg, tab) => { view.innerHTML = "..."; };                                    // #/program/<arg>/<tab>
MMX.taskTabs.push({key: "timeline", label: "Timeline", render: (name, t) => { $("#tabBody").innerHTML = "..."; }});
MMX.onTask.push((name, t, tab) => {});            // after a task page renders
MMX.onAppTab.push((name, t, inventory, rows) => {}); // after a task's Application tab renders (statements table in #appBody)
MMX.onTasks.push(tasks => {});                     // after the Migration tasks page renders (button area: #newTask's parent)
```
