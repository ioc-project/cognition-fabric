# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Read CF registration through the documented Management HTTP API only."""

from datetime import datetime
from http.client import HTTPException
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class APIError(Exception):
    """The Management API could not supply a usable response."""


class RegistrationError(Exception):
    """API-reported registration does not meet the requested conditions."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def get_json(base_url, path, token=''):
    try:
        parsed = urlsplit(base_url)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment):
            raise ValueError()
        parsed.port
    except ValueError:
        raise APIError('Management API URL must be HTTP(S) without credentials, query or fragment') from None
    loopback = parsed.hostname in ('localhost', '127.0.0.1', '::1')
    if token and parsed.scheme != 'https' and not loopback:
        raise APIError('Management API credentials require HTTPS except on loopback')
    try:
        headers = {'Accept': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        request = Request(base_url.rstrip('/') + path, headers=headers)
        proxy = ProxyHandler({}) if loopback else ProxyHandler()
        with build_opener(proxy, NoRedirect()).open(request, timeout=5) as response:
            data = response.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise ValueError()
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except HTTPError as error:
        message = ('Management API authorization failed' if error.code in (401, 403)
                   else 'Management API request failed')
        raise APIError(message) from None
    except (URLError, OSError, HTTPException):
        raise APIError('Management API is unreachable') from None
    except (ValueError, UnicodeError):
        raise APIError('Management API returned an invalid response') from None


def records(document, key):
    items = document.get(key)
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise APIError('Management API returned an invalid response')
    return items


def timestamp(value):
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if result.tzinfo is None:
            raise ValueError()
        return result
    except (AttributeError, TypeError, ValueError):
        raise RegistrationError('The requested timestamp and API last_seen must include a timezone') from None


def read_registrations(base_url, cfn_name, token=''):
    nodes = records(get_json(base_url, '/api/cognition-fabric-nodes', token), 'nodes')
    matching = [node for node in nodes if node.get('name') == cfn_name]
    if len(matching) != 1:
        raise RegistrationError('Expected one configured CFN in Management API')
    node = matching[0]
    cfn_id = node.get('id')
    if not isinstance(cfn_id, str) or not cfn_id or node.get('enabled') is not True:
        raise RegistrationError('Management API does not report an enabled CFN')
    config = get_json(base_url, '/api/cognitive-fabric-node/' + quote(cfn_id, safe='') + '/workspaces', token)
    workspaces = [item for item in records(config, 'workspaces') if item.get('workspace_name') == 'Default Workspace']
    if len(workspaces) != 1:
        raise RegistrationError('Management API does not report one Default Workspace for the CFN')
    workspace_id = workspaces[0].get('workspace_id')
    workspace_ids = node.get('workspace_ids')
    if not isinstance(workspace_id, str) or not workspace_id:
        raise APIError('Management API returned an invalid response')
    if workspace_ids is not None and (not isinstance(workspace_ids, list)
                                      or any(not isinstance(item, str) for item in workspace_ids)):
        raise APIError('Management API returned an invalid response')
    if workspace_ids is not None and workspace_id not in workspace_ids:
        raise RegistrationError('Management API workspace association is inconsistent')
    engines = records(get_json(base_url, '/api/cognition-engines?' + urlencode({'cfn_id': cfn_id}), token), 'cognition_engines')
    result = []
    for engine in engines:
        if engine.get('cfn_id') != cfn_id:
            continue
        if (any(not isinstance(engine.get(key), str) for key in ('name', 'version', 'status'))
                or not isinstance(engine.get('enabled'), bool)
                or (engine.get('last_seen') is not None and not isinstance(engine['last_seen'], str))):
            raise APIError('Management API returned an invalid response')
        result.append({key: engine.get(key) for key in ('name', 'version', 'status', 'enabled', 'last_seen')})
    return {'workspace': 'Default Workspace', 'cfn_name': cfn_name, 'cfn_id': cfn_id,
            'ces': sorted(result, key=lambda ce: (ce['name'], ce['version']))}


def read_registration(base_url, cfn_name, ce_name, token=''):
    report = read_registrations(base_url, cfn_name, token)
    matching = [engine for engine in report['ces'] if engine['name'] == ce_name]
    if not matching:
        raise RegistrationError('Expected one configured CE on the CFN in Management API')
    if len(matching) > 1:
        enabled = [engine for engine in matching if engine.get('enabled') is True]
        if len(enabled) != 1:
            raise RegistrationError('Management API reports several CE versions with the configured name')
        matching = enabled
    engine = matching[0]
    if not engine['version'] or not engine['status']:
        raise APIError('Management API returned an invalid response')
    return {'workspace': report['workspace'], 'cfn_name': cfn_name, 'cfn_id': report['cfn_id'],
            'ce_name': ce_name, 'ce_version': engine['version'],
            'ce_status': engine['status'], 'ce_enabled': engine['enabled'],
            'last_seen': engine.get('last_seen')}


def verify_registration(record, *, cfn_id=None, since=None):
    if cfn_id is not None and record['cfn_id'] != cfn_id:
        raise RegistrationError('Management API reports a different CFN identity')
    if not record['ce_enabled'] or record['ce_status'].lower() != 'online':
        raise RegistrationError('Management API does not report the CE enabled and online')
    if since is not None:
        if record['last_seen'] is None or timestamp(record['last_seen']) <= timestamp(since):
            raise RegistrationError('Management API last_seen has not advanced after the requested timestamp')
