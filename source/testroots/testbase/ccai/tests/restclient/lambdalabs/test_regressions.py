"""
    .. module:: test_regressions
        :platform: Darwin, Linux, Unix, Windows
        :synopsis: Regression tests for the December 2026 fixes — cursor
                   cycles (MYT-794), terminated instances while waiting
                   (MYT-795), constructor aspects honoured (MYT-453) and one
                   reused, closable session that honours ``aspects.session``
                   (MYT-798).

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


import time

import requests_mock as rm_module

from requests import Session

from ccai import testbase

from ccai.restclient.lambdalabs.apigroups.pagingsupport import (
    collect_all_pages
)
from ccai.restclient.lambdalabs.aspectslambdalabs import AspectsLambdalabs
from ccai.restclient.lambdalabs.exceptions.lambdalabserrors import (
    LambdalabsError, LambdalabsInstanceFailedError
)
from ccai.restclient.lambdalabs.lambdalabsclient import LambdalabsClient
from ccai.restclient.lambdalabs.model.lambdalabsinstance import (
    LambdalabsInstance
)

from testbase.ccai.tests.restclient.lambdalabs.testsupport import (
    API, TEST_HOST, data_envelope, make_client, make_credential
)


# ----------------------------------------------------------------------
# MYT-794: a repeating cursor ends the traversal with an error
# ----------------------------------------------------------------------

def test_repeated_cursor_raises():
    calls = {"count": 0}

    def fetch_page(cursor):
        calls["count"] += 1
        if calls["count"] > 50:
            raise AssertionError("unbounded loop: 50 pages for one cursor")
        rtnval = ([calls["count"]], "abc")
        return rtnval

    with testbase.raises(LambdalabsError):
        collect_all_pages(fetch_page=fetch_page)

    assert calls["count"] == 2
    return


# ----------------------------------------------------------------------
# MYT-795: a terminated instance fails the wait at once
# ----------------------------------------------------------------------

@testbase.parametrize("status", ["terminating", "terminated"])
def test_terminated_instance_fails_fast(status):
    client = make_client()
    instance = LambdalabsInstance(identifier="i-1", name="n", status=status,
                                  region="us-east-1",
                                  instance_type_name="gpu_1x_a10")
    client.get_instance = lambda **kwargs: instance

    aspects = AspectsLambdalabs(wait_running_timeout_seconds=5.0,
                                wait_running_interval_seconds=0.05)
    started = time.time()
    with testbase.raises(LambdalabsInstanceFailedError):
        client.wait_until_running(instance_id="i-1", aspects=aspects)

    assert time.time() - started < 1.0
    return


# ----------------------------------------------------------------------
# MYT-453: the constructor aspects apply when a call omits aspects
# ----------------------------------------------------------------------

def test_constructor_aspects_apply_when_call_omits_them():
    aspects = AspectsLambdalabs(wait_running_timeout_seconds=0.0,
                                wait_running_interval_seconds=0.0)
    client = LambdalabsClient(credential=make_credential(), host=TEST_HOST,
                              aspects=aspects)
    booting = LambdalabsInstance(identifier="i-1", name="n", status="booting",
                                 region="us-east-1",
                                 instance_type_name="gpu_1x_a10")
    client.get_instance = lambda **kwargs: booting

    # The module default would wait 20 minutes; the constructor's zero timeout
    # ends the wait after the first poll.
    with testbase.raises(TimeoutError):
        client.wait_until_running(instance_id="i-1")

    assert client.resolve_aspects(aspects=None) is aspects
    return


# ----------------------------------------------------------------------
# MYT-798: one session per client, aspects.session honoured, closable
# ----------------------------------------------------------------------

def test_session_is_reused_across_calls():
    client = make_client()
    with rm_module.Mocker() as mock:
        mock.get("{}/instances".format(API), json=data_envelope(payload=[]))
        client.list_instances()
        first = client._session
        client.list_instances()
        second = client._session

    assert first is not None
    assert first is second
    assert first.headers["Authorization"].startswith("Bearer ")
    return


def test_aspects_session_is_used():
    used = []

    class RecordingSession(Session):
        def request(self, *args, **kwargs):
            used.append(kwargs.get("url"))
            return super().request(*args, **kwargs)

    recording = RecordingSession()
    client = make_client()
    with rm_module.Mocker() as mock:
        mock.get("{}/instances".format(API), json=data_envelope(payload=[]))
        client.list_instances(aspects=AspectsLambdalabs(session=recording))

    assert used == ["{}/instances".format(API)]
    assert client._session is None
    return


def test_close_releases_the_owned_session():
    client = make_client()
    closed = []
    with rm_module.Mocker() as mock:
        mock.get("{}/instances".format(API), json=data_envelope(payload=[]))
        client.list_instances()

    owned = client._session
    owned.close = lambda: closed.append(True)
    client.close()

    assert closed == [True]
    assert client._session is None
    return
