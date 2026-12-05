import pytest
from scripts import snapshot_production_sources as snapshot


class Channel:
    def __init__(self, output=(), errors=(), exit_code=0):
        self.output=list(output);self.errors=list(errors);self.exit_code=exit_code;self.closed=False
    def recv_ready(self):return bool(self.output)
    def recv_stderr_ready(self):return bool(self.errors)
    def recv(self,size):return self.output.pop(0)
    def recv_stderr(self,size):return self.errors.pop(0)
    def exit_status_ready(self):return not self.output and not self.errors
    @property
    def eof_received(self):return not self.output and not self.errors
    def recv_exit_status(self):return self.exit_code
    def close(self):self.closed=True


def test_reads_binary_output_and_drains_diagnostics():
    c=Channel([b'\x00one',b'\xfftwo'],[b'warning',b'diagnostic'])
    assert snapshot.read_snapshot(c)==b'\x00one\xfftwo'
    assert c.closed and not c.errors


def test_exit_status_does_not_discard_late_output_before_eof(monkeypatch):
    class EarlyStatus(Channel):
        late=False
        def exit_status_ready(self):return True
        @property
        def eof_received(self):return self.late and not self.output
    c=EarlyStatus([b'first'])
    def tick(_):
        if not c.late:c.output.append(b'last');c.late=True
    monkeypatch.setattr(snapshot.time,'sleep',tick)
    assert snapshot.read_snapshot(c)==b'firstlast'


@pytest.mark.parametrize('kind',['output','error','remote','timeout'])
def test_transport_limits_close_channel_without_exposing_remote_details(kind,monkeypatch):
    c=Channel([b'sensitive-output'] if kind=='output' else [],
              [b'sensitive-error'] if kind=='error' else [],1 if kind=='remote' else 0)
    if kind=='timeout':
        ticks=iter([0,61]);monkeypatch.setattr(snapshot.time,'monotonic',lambda:next(ticks))
    with pytest.raises((ValueError,RuntimeError,TimeoutError)) as error:
        snapshot.read_snapshot(c,max_bytes=2)
    assert c.closed and 'sensitive' not in str(error.value)
