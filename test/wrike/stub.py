"""stub.py - A stand-in for Wrike's API v4, for testing gnoto without a Wrike account.

Run by:  test/testbed/testbed.sh services, in python:3.14-slim, on the test bed's
         network as wrike-stub, port 8080
Usage:   python3 stub.py [--token <token>]

Holds its state in memory: spaces, workflows and their statuses, folders,
custom fields, tasks with their custom fields, comments and attachments,
webhooks and request forms. It answers the calls gnoto makes, in Wrike's shape,
with a bearer token required. Parameters come as a query string or a form body,
as Wrike takes them, and those Wrike takes as JSON are parsed.

Test helpers, which need no token:
  POST /_test/fail?count=N&code=C   the next N API calls answer C
  GET  /_test/state                  the whole state, as JSON
  POST /_test/form                   adds a request form: a JSON body with
                                     title, spaceId and pages, and, which
                                     Wrike's API doesn't show, _folderId and
                                     _status for its tasks, and each
                                     question's _map: "title", or
                                     {"customField": <id>}, or by default
                                     the description
  POST /_test/submit                 submits a form, as a requester does: a
                                     JSON body with form, its ID, answers,
                                     each question's title to its answer or
                                     list of answers, leaving out those the
                                     form hid, attachment, {name, content},
                                     and author. The task gets each answer
                                     where the question maps it, the rest in
                                     its description in the shape Wrike
                                     writes, and the attachment's name there
                                     too.
  POST /_test/bot                    sets whether the bot is an account
                                     admin: a JSON body {"admin": false}
                                     makes it a Regular User, which Wrike
                                     lets make no workflow or space, as an
                                     account may set it
  POST /_test/members                sets a space's members, as an admin
                                     does in Wrike: a JSON body with spaceId
                                     and members, [{id, isManager}]
  POST /_test/workflow               makes or remakes a space's own
                                     workflow, as its admin does in Wrike,
                                     which the API can't: a JSON body with
                                     spaceId, name and statuses, [{name,
                                     group, color}]. The account's workflows
                                     list it apart, as Wrike's do
  POST /_test/reset                  forgets everything, the bot an admin
                                     again
"""

import html
import itertools
import json
import random
import string
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TOKEN = sys.argv[sys.argv.index('--token') + 1] if '--token' in sys.argv else 'stub-token'
BOT = {'id': 'KUSTUBBOT', 'type': 'Person', 'firstName': 'gnoto', 'lastName': 'Bot'}
USER_TYPES = [{'id': 'IEUSERTYPEOWNER0', 'title': 'Owner'}, {'id': 'IEUSERTYPEADMIN0', 'title': 'Admin'},
              {'id': 'IEUSERTYPEREGULR', 'title': 'Regular User'}, {'id': 'IEUSERTYPEEXTERN', 'title': 'External User'},
              {'id': 'IEUSERTYPECOLLAB', 'title': 'Collaborator'}]
LOCK = threading.Lock()
IDS = itertools.count(1)
RUN = ''.join(random.choices(string.ascii_uppercase + string.digits, k=4))
STATE = {}
FAIL = {'count': 0, 'code': 500}


def reset():
    STATE.clear()
    STATE.update(spaces={}, workflows={}, folders={}, fields={}, tasks={}, webhooks={}, forms={},
                 attachments={}, calls=[], bot_admin=True, legacy={})


def bot():
    """The bot as Wrike's contacts and users answer, an admin or a Regular User"""
    admin = STATE['bot_admin']
    return {**BOT, 'userTypeId': USER_TYPES[1 if admin else 2]['id'],
            'profiles': [{'accountId': 'IESTUBAC', 'role': 'User', 'admin': admin, 'owner': False,
                          'external': False, 'active': True, 'email': 'bot@example.invalid'}]}


def new_id(prefix, width=16):
    """An ID unique to this stub's run, as Wrike's are for good: gnoto derives a
    run's uid from its task's ID, so a stub started again mustn't repeat one."""
    head = prefix[:width - 10]
    return head + RUN + str(next(IDS)).zfill(width - len(head) - len(RUN))


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def stamp():
    """now(), to the microsecond, so things made a moment apart sort apart"""
    t = time.time()
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(t)) + f'.{int(t % 1 * 1e6):06d}Z'


def as_json(value):
    if value is None:
        return None
    try:
        return json.loads(value)
    except ValueError:
        return value


def task_view(task, fields=()):
    view = {k: v for k, v in task.items() if k not in ('comments', 'attachmentIds')}
    return view


def new_task(folder, title, description='', status=None, fields=(), author=None):
    task = {'id': new_id('MASTUBTASK', 12), 'title': title, 'description': description,
            'customStatusId': status, 'customFields': list(fields), 'parentIds': [folder],
            'authorIds': [author or BOT['id']], 'scope': 'WsTask', 'createdDate': stamp(),
            'comments': [], 'attachmentIds': []}
    STATE['tasks'][task['id']] = task
    return task


def attach(task, name, raw):
    att = {'id': new_id('IEATT'), 'name': name, 'taskId': task['id'], 'size': len(raw),
           'content': raw.decode('latin-1')}
    STATE['attachments'][att['id']] = att
    task['attachmentIds'].append(att['id'])
    return att


def form_text(text):
    """Text as Wrike writes it into a form's task, which gives + as &#43;"""
    return html.escape(text).replace('+', '&#43;')


def submit(body):
    """A form's task, as Wrike makes it: each answer where its question maps
    it, and the rest in the description, as the question's title in bold and
    each answer on a line below, in the form's order. A question shown and
    left blank is its title alone, and one the form hid isn't there. A real
    gnoto request's description, in part:
    <b>Taxonomy reference [--ampliseq.dada_ref_taxonomy]</b><br /><br /><b>Taxa to exclude
    [--ampliseq.exclude_taxa]</b><br />mitochondria<br />chloroplast<br /><br />
    It writes + as &#43;. An answer given as "" is a question shown and left
    blank, and one not given at all, a question the form hid."""
    form = STATE['forms'][body['form']]
    answers, upload = body.get('answers', {}), body.get('attachment')
    title, fields, blocks, seen = '', [], [], set()
    for question in (q for page in form['pages'] for q in page['fields']):
        # A follow-up asked under several options is answered under one
        if question['title'] in seen:
            continue
        seen.add(question['title'])
        if question['type'] == 'Attachment':
            if upload:
                blocks.append(f"<b>{form_text(question['title'])}</b><br />{form_text(upload['name'])}<br />")
            continue
        if question['title'] not in answers:
            continue
        answer = answers[question['title']]
        values = [str(v) for v in (answer if isinstance(answer, list) else [answer]) if v not in (None, '')]
        where = question.get('_map', 'description')
        if where == 'title':
            title = values[0] if values else ''
        elif isinstance(where, dict):
            if values:
                fields.append({'id': where['customField'], 'value': values[0] if len(values) == 1 else json.dumps(values)})
        else:
            blocks.append(f"<b>{form_text(question['title'])}</b><br />"
                          + ''.join(f"{form_text(v)}<br />" for v in values))
    task = new_task(form['_folderId'], title, '<br />'.join(blocks), form.get('_status'), fields,
                    body.get('author'))
    if upload:
        attach(task, upload['name'], upload['content'].encode('latin-1'))
    return {'formId': form['id'], 'projectId': form['_folderId'], 'taskId': task['id']}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, code, body, ctype='application/json'):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def data(self, kind, items):
        self.answer(200, {'kind': kind, 'data': items})

    def error(self, code, text):
        self.answer(code, {'errorDescription': text, 'error': 'stub'})

    def params(self):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b''
        if raw and 'x-www-form-urlencoded' in (self.headers.get('Content-Type') or 'x-www-form-urlencoded'):
            if not self.headers.get('X-File-Name'):
                query.update({k: v[0] for k, v in parse_qs(raw.decode(), keep_blank_values=True).items()})
        return url.path, query, raw

    def do_GET(self):
        self.route('GET')

    def do_POST(self):
        self.route('POST')

    def do_PUT(self):
        self.route('PUT')

    def do_DELETE(self):
        self.route('DELETE')

    def route(self, verb):
        path, p, raw = self.params()
        with LOCK:
            if path.startswith('/_test/'):
                return self.test_route(verb, path, p, raw)
            if path.startswith('/sts'):
                # STS's GetCallerIdentity, which gnoto's lint asks, for the test
                # bed's AWS stand-ins
                return self.answer(200, (
                    '<GetCallerIdentityResponse xmlns="https://sts.amazonaws.com/doc/2011-06-15/">'
                    '<GetCallerIdentityResult><Arn>arn:aws:iam::000000000000:user/gnoto/stand-in</Arn>'
                    '<UserId>STANDIN</UserId><Account>000000000000</Account></GetCallerIdentityResult>'
                    '<ResponseMetadata><RequestId>stub</RequestId></ResponseMetadata>'
                    '</GetCallerIdentityResponse>').encode(), 'text/xml')
            STATE['calls'].append({'verb': verb, 'path': path, 'params': p})
            if self.headers.get('Authorization') != 'bearer ' + TOKEN:
                return self.error(401, 'Not authorized')
            if FAIL['count'] > 0:
                FAIL['count'] -= 1
                return self.error(FAIL['code'], 'Injected failure')
            parts = [x for x in path.split('/') if x][2:]
            try:
                return self.api(verb, parts, p, raw)
            except KeyError as missing:
                return self.error(404, f'Not found: {missing}')

    def test_route(self, verb, path, p, raw):
        if path == '/_test/fail':
            FAIL['count'] = int(p.get('count', 1))
            FAIL['code'] = int(p.get('code', 500))
            return self.answer(200, FAIL)
        if path == '/_test/state':
            return self.answer(200, STATE)
        if path == '/_test/reset':
            reset()
            return self.answer(200, {})
        if path == '/_test/form':
            form = json.loads(raw)
            form['id'] = new_id('IEFORM')
            STATE['forms'][form['id']] = form
            return self.data('requestForms', [form])
        if path == '/_test/submit':
            return self.data('requestFormSubmits', [submit(json.loads(raw))])
        if path == '/_test/bot':
            STATE['bot_admin'] = bool(json.loads(raw)['admin'])
            return self.data('contacts', [bot()])
        if path == '/_test/workflow':
            body = json.loads(raw)
            wf = next((w for w in STATE['workflows'].values()
                       if w.get('spaceId') == body['spaceId'] and w['name'] == body['name']), None)
            if wf is None:
                wf = {'id': new_id('IEWF'), 'name': body['name'], 'spaceId': body['spaceId'], 'standard': False,
                      'hidden': False, 'customStatuses': []}
                STATE['workflows'][wf['id']] = wf
            # A status kept by name keeps its ID, as one edited in Wrike does
            had = {x['name']: x['id'] for x in wf['customStatuses']}
            wf['customStatuses'] = [{'id': had.get(x['name']) or new_id('IEST'), 'hidden': False, **x}
                                    for x in body['statuses']]
            return self.data('workflows', [wf])
        if path == '/_test/members':
            body = json.loads(raw)
            STATE['spaces'][body['spaceId']]['_members'] = [
                {'id': m['id'], 'accessRoleId': 'IEACCESSROLEFULL', 'isManager': bool(m.get('isManager'))}
                for m in body['members']]
            return self.answer(200, {})
        return self.error(404, path)

    def space_view(self, space, p):
        view = {k: v for k, v in space.items() if k != '_members'}
        if 'members' in (as_json(p.get('fields')) or []):
            view['members'] = space['_members']
        return view

    def refused(self):
        """Answers as Wrike does a Regular User making a workflow, or a space
        where the account keeps them from it, and says whether it did"""
        if STATE['bot_admin']:
            return False
        self.error(403, 'Access to the requested entity is denied')
        return True

    def api(self, verb, parts, p, raw):
        s = STATE
        match (verb, parts):
            case ('GET', ['contacts']):
                return self.data('contacts', [bot()])
            case ('GET', ['users', uid]):
                if uid != BOT['id']:
                    raise KeyError(uid)
                return self.data('users', [bot()])
            case ('GET', ['user_types']):
                return self.data('userTypes', USER_TYPES)
            case ('GET', ['spaces']):
                return self.data('spaces', [self.space_view(x, p) for x in s['spaces'].values()])
            case ('POST', ['spaces']):
                if self.refused():
                    return
                # Its maker is its admin, as in Wrike, unless members are given
                members = as_json(p.get('members')) if 'members' in p else [{'id': BOT['id'], 'isManager': True}]
                space = {'id': new_id('MQSPACE', 12), 'title': p['title'], 'accessType': p.get('accessType'),
                         'defaultTaskWorkflowId': p.get('defaultTaskWorkflowId'),
                         '_members': [{'id': m['id'], 'accessRoleId': 'IEACCESSROLEFULL',
                                       'isManager': bool(m.get('isManager'))} for m in members]}
                s['spaces'][space['id']] = space
                return self.data('spaces', [self.space_view(space, p)])
            case ('GET', ['spaces', sid]):
                return self.data('spaces', [self.space_view(s['spaces'][sid], p)])
            case ('PUT', ['spaces', sid]):
                s['spaces'][sid].update({k: v for k, v in p.items() if k in ('defaultTaskWorkflowId', 'title')})
                return self.data('spaces', [self.space_view(s['spaces'][sid], p)])
            case ('GET', ['workflows']):
                # The account's alone, as in Wrike: a space's own list apart
                return self.data('workflows', [w for w in s['workflows'].values() if not w.get('spaceId')])
            case ('GET', ['spaces', sid, 'workflows']):
                return self.data('workflows', [w for w in s['workflows'].values() if w.get('spaceId') == sid])
            case ('POST', ['workflows']):
                if self.refused():
                    return
                wf = {'id': new_id('IEWF'), 'name': p['name'], 'standard': False, 'hidden': False,
                      'customStatuses': [{'id': new_id('IESTNEW'), 'name': 'New', 'group': 'Active', 'hidden': False}]}
                s['workflows'][wf['id']] = wf
                return self.data('workflows', [wf])
            case ('PUT', ['workflows', wid]):
                if self.refused():
                    return
                wf = s['workflows'][wid]
                status = as_json(p.get('customStatus'))
                if isinstance(status, dict):
                    if status.get('id'):
                        next(x for x in wf['customStatuses'] if x['id'] == status['id']).update(status)
                    else:
                        wf['customStatuses'].append({'id': new_id('IEST'), **status})
                return self.data('workflows', [wf])
            case ('GET', ['spaces', sid, 'folders']):
                return self.data('folders', [f for f in s['folders'].values() if f['spaceId'] == sid])
            case ('POST', ['folders', parent, 'folders']):
                space = parent if parent in s['spaces'] else s['folders'][parent]['spaceId']
                # Its link names it by the number of Wrike's older API
                legacy = str(4600000000 + next(IDS))
                folder = {'id': new_id('MQFOLDER', 12), 'title': p['title'], 'spaceId': space,
                          'scope': 'WsFolder', 'parentIds': [parent], 'createdDate': stamp(),
                          'permalink': f'https://www.wrike.com/open.htm?id={legacy}'}
                s['folders'][folder['id']] = folder
                s['legacy'][legacy] = folder['id']
                return self.data('folders', [folder])
            case ('GET', ['folders', ids]):
                # By ID, several at once, which alone says when each was made
                return self.data('folders', [s['folders'][f] for f in ids.split(',')])
            case ('GET', ['ids']):
                return self.data('ids', [{'id': s['legacy'][i], 'apiV2Id': i} for i in as_json(p['ids'])
                                         if i in s['legacy']])
            case ('GET', ['spaces', sid, 'customfields']):
                return self.data('customfields', [f for f in s['fields'].values() if f.get('spaceId') == sid])
            case ('POST', ['customfields']):
                field = {'id': new_id('IECF'), 'title': p['title'], 'type': p['type'], 'spaceId': p.get('spaceId'),
                         'settings': as_json(p.get('settings')) or {}}
                s['fields'][field['id']] = field
                return self.data('customfields', [field])
            case ('PUT', ['customfields', fid]):
                s['fields'][fid]['settings'].update(as_json(p.get('settings')) or {})
                return self.data('customfields', [s['fields'][fid]])
            case ('GET', ['webhooks']):
                return self.data('webhooks', list(s['webhooks'].values()))
            case ('GET', ['webhooks', wid]):
                return self.data('webhooks', [s['webhooks'][wid]])
            case ('POST', ['folders', fid, 'webhooks']):
                events = p.get('events', '').strip('[]')
                hook = {'id': new_id('IEHOOK'), 'folderId': fid, 'hookUrl': p['hookUrl'], 'status': 'Active',
                        'events': [e for e in events.split(',') if e], 'secret': p.get('secret')}
                s['webhooks'][hook['id']] = hook
                return self.data('webhooks', [hook])
            case ('PUT', ['webhooks', wid]):
                s['webhooks'][wid]['status'] = p.get('status', 'Active')
                return self.data('webhooks', [s['webhooks'][wid]])
            case ('DELETE', ['webhooks', wid]):
                del s['webhooks'][wid]
                return self.data('webhooks', [])
            case ('GET', ['spaces', sid, 'request_forms']):
                return self.data('requestForms', [f for f in s['forms'].values() if f.get('spaceId') == sid])
            case ('GET', ['request_forms']):
                return self.data('requestForms', list(s['forms'].values()))
            case ('GET', ['request_forms', rid]):
                return self.data('requestForms', [s['forms'][rid]])
            case ('POST', ['folders', fid, 'tasks']):
                task = new_task(fid, p['title'], p.get('description', ''), p.get('customStatus'),
                                as_json(p.get('customFields')) or [], p.get('_author'))
                return self.data('tasks', [task_view(task)])
            case ('GET', ['folders', fid, 'tasks']):
                tasks = [task_view(t) for t in s['tasks'].values() if fid in t['parentIds'] and t['scope'] == 'WsTask']
                return self.answer(200, {'kind': 'tasks', 'data': tasks})
            case ('GET', ['tasks', tid]):
                # The optional fields Wrike's reference lists for reading tasks by
                # ID. Custom fields, parents and the description come anyway.
                allowed = {'cascadingFields', 'customItemTypeId', 'billingType', 'attachmentCount', 'workScheduleId',
                           'responsiblePlaceholderIds', 'effortAllocation', 'recurrent', 'finance'}
                if set(as_json(p.get('fields')) or []) - allowed:
                    return self.error(400, f'Parameter fields value is invalid: {p["fields"]}')
                return self.data('tasks', [task_view(s['tasks'][tid])])
            case ('PUT', ['tasks', tid]):
                task = s['tasks'][tid]
                if task['scope'] != 'WsTask':
                    return self.error(404, 'deleted')
                if 'customStatus' in p:
                    task['customStatusId'] = p['customStatus']
                for change in as_json(p.get('customFields')) or []:
                    task['customFields'] = [f for f in task['customFields'] if f['id'] != change['id']]
                    if change.get('value', '') != '':
                        task['customFields'].append(change)
                return self.data('tasks', [task_view(task)])
            case ('DELETE', ['tasks', tid]):
                s['tasks'][tid]['scope'] = 'RbTask'
                return self.data('tasks', [task_view(s['tasks'][tid])])
            case ('GET', ['tasks', tid, 'comments']):
                return self.data('comments', s['tasks'][tid]['comments'])
            case ('POST', ['tasks', tid, 'comments']):
                comment = {'id': new_id('IECOMMENT'), 'authorId': BOT['id'], 'text': p['text'],
                           'plainText': p.get('plainText') == 'true', 'createdDate': now()}
                s['tasks'][tid]['comments'].append(comment)
                return self.data('comments', [comment])
            case ('GET', ['tasks', tid, 'attachments']):
                ids = s['tasks'][tid]['attachmentIds']
                return self.data('attachments', [{k: v for k, v in s['attachments'][a].items() if k != 'content'}
                                                 for a in ids])
            case ('POST', ['tasks', tid, 'attachments']):
                att = attach(s['tasks'][tid], self.headers.get('X-File-Name'), raw)
                return self.data('attachments', [{k: v for k, v in att.items() if k != 'content'}])
            case ('GET', ['attachments', aid, 'download']):
                return self.answer(200, s['attachments'][aid]['content'].encode('latin-1'), 'application/octet-stream')
        return self.error(404, f'The stub has no {verb} {"/".join(parts)}')


if __name__ == '__main__':
    reset()
    ThreadingHTTPServer(('0.0.0.0', 8080), Handler).serve_forever()
