import io
import pytest
from scripts import test_host


@pytest.mark.parametrize('note',['PW: synthetic','47.82.3.154 PW: first PW: second'])
def test_bad_credential_note_does_not_connect(tmp_path,monkeypatch,note):
    path=tmp_path/'note';path.write_text(note)
    monkeypatch.setenv('BETA_SSH_CREDENTIAL_NOTE',str(path))
    monkeypatch.setattr(test_host.paramiko,'SSHClient',lambda:pytest.fail('Must validate before connection'))
    with pytest.raises(ValueError,match='expected host'):test_host.connect()


@pytest.mark.parametrize('outcome',['success','wrong_host','auth_error'])
def test_identity_timeouts_and_failure_cleanup(tmp_path,monkeypatch,outcome):
    path=tmp_path/'note';path.write_text('47.82.3.154\nPW: synthetic-only')
    monkeypatch.setenv('BETA_SSH_CREDENTIAL_NOTE',str(path))
    class Client:
        closed=False
        def load_host_keys(self,path):assert path.endswith('known_hosts')
        def set_missing_host_key_policy(self,p):assert isinstance(p,test_host.paramiko.RejectPolicy)
        def connect(self,host,**kwargs):
            assert host=='47.82.3.154'
            assert kwargs['timeout']==kwargs['banner_timeout']==kwargs['auth_timeout']==20
            if outcome=='auth_error':raise RuntimeError('Synthetic auth error')
        def exec_command(self,cmd,timeout):
            assert cmd=='hostname' and timeout==20
            return None,io.BytesIO(b'iZt4n5duosw1toc8qionxnZ' if outcome=='success' else b'other'),None
        def close(self):self.closed=True
    client=Client();monkeypatch.setattr(test_host.paramiko,'SSHClient',lambda:client)
    if outcome=='success':assert test_host.connect() is client and not client.closed
    else:
        with pytest.raises(RuntimeError):test_host.connect()
        assert client.closed
