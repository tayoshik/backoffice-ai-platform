"""T128 no-network unit/integration suite: bounded Azure Blob Block REST semantics."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

from boai.azure_rest import AzureRest, ProtocolBlocked, Response
from boai.blob_blocks import (BlobBlockUpload, BLOCK_BYTES, MAX_FILE_BYTES,
                              create_plan, load_plan, save_plan)


class Token:
    def __init__(self): self.audiences=[]
    def token(self, audience):
        self.audiences.append(audience)
        return 'fake-blob-token'


class MemoryAzureBlob:
    """In-memory double; never connects to Azure or assumes Blob REST is deployed."""
    def __init__(self):
        self.calls=[]
        self.staged={}
        self.committed=[]
        self.blob=None
        self.properties={}
        self.etag='"etag-v1"'
        self.loss_stage_once=False
        self.loss_commit_once=False
        self.fail_stage_status=None
        self.fail_commit_status=None
        self.block_list_unknown=False
        self.block_list_wrong_size=False
        self.tamper_range=False
        self.range_status=206
        self.range_wrong_content_range=False
        self.head_missing_md5=False
        self.head_etag_change=False
        self.error_http=None
        self.deny_auth=False
        self.malformed_list=False
        self.malformed_block_count=False
        self.overwrite_committed=False
        self.new_blocks=0

    def __call__(self, method,url,headers,body):
        self.calls.append((method,url,dict(headers),body))
        assert url.startswith('https://storage001.blob.core.windows.net/quarantine/doc001')
        assert headers['Authorization']=='Bearer fake-blob-token'
        assert headers['x-ms-version']=='2023-11-03'
        if self.deny_auth:
            return Response(403,{},b'')
        if self.error_http is not None:
            return Response(self.error_http,{},b'')
        q=parse_qs(urlsplit(url).query)
        if method=='HEAD':
            if self.blob is None:
                return Response(404,{},b'')
            props={'x-ms-meta-sourcesha256':self.properties.get('sha',''),
                   'x-ms-meta-uploadid':self.properties.get('uid',''),
                   'Content-Length':str(len(self.blob)),
                   'Content-MD5':self.properties.get('md5',''),
                   'ETag':'"changed"' if self.head_etag_change and sum(x[0]=='HEAD' for x in self.calls)>1 else self.etag}
            if self.head_missing_md5: props.pop('Content-MD5')
            return Response(200,props,b'')
        if method=='GET' and q.get('comp')==['blocklist']:
            if self.malformed_list:
                return Response(200,{},b'<BlockList><UncommittedBlocks><Block>')
            if self.blob is None and not self.staged and not self.committed and not self.block_list_unknown:
                return Response(404,{},b'')
            root=ET.Element('BlockList')
            c=ET.SubElement(root,'CommittedBlocks')
            for bid,raw in self.committed:
                e=ET.SubElement(c,'Block');ET.SubElement(e,'Name').text=bid;ET.SubElement(e,'Size').text=str(len(raw))
            u=ET.SubElement(root,'UncommittedBlocks')
            all_blocks=dict(self.staged)
            if self.block_list_unknown: all_blocks['YmFk']=b'x'
            for bid,raw in all_blocks.items():
                e=ET.SubElement(u,'Block');ET.SubElement(e,'Name').text=bid
                ET.SubElement(e,'Size').text=str(len(raw)+1 if self.block_list_wrong_size else len(raw))
            if self.malformed_block_count:
                ET.SubElement(root,'Mystery').text='unexpected'
            return Response(200,{},ET.tostring(root))
        if method=='GET':
            if self.blob is None:
                return Response(404,{},b'')
            if headers.get('If-Match')!=self.etag:
                return Response(412,{},b'')
            m=re.fullmatch(r'bytes=(\d+)-(\d+)',headers['x-ms-range'])
            a,b=map(int,m.groups())
            data=self.blob[a:b+1]
            if self.tamper_range: data=b'Z'+data[1:]
            cr=f'bytes {a}-{b}/{len(self.blob)}'
            if self.range_wrong_content_range: cr='bytes 0-0/1'
            return Response(self.range_status,{'Content-Range':cr},data)
        if method=='PUT' and q.get('comp')==['block']:
            bid=q['blockid'][0]
            assert base64.b64decode(bid,validate=True)
            assert base64.b64encode(hashlib.md5(body,usedforsecurity=False).digest()).decode()==headers['Content-MD5']
            self.staged[bid]=body
            self.new_blocks+=1
            if self.fail_stage_status is not None:
                return Response(self.fail_stage_status,{},b'')
            if self.loss_stage_once:
                self.loss_stage_once=False
                raise ProtocolBlocked('NETWORK_UNAVAILABLE')
            return Response(201,{},b'')
        if method=='PUT' and q.get('comp')==['blocklist']:
            assert headers['If-None-Match']=='*'
            if self.blob is not None and not self.overwrite_committed:
                return Response(412,{},b'')
            if self.fail_commit_status is not None:
                return Response(self.fail_commit_status,{},b'')
            root=ET.fromstring(body)
            ids=[x.text for x in root]
            if any(x.tag!='Uncommitted' for x in root): return Response(400,{},b'')
            if any(i not in self.staged for i in ids): return Response(400,{},b'')
            self.committed=[(i,self.staged[i]) for i in ids]
            self.blob=b''.join(self.staged[i] for i in ids)
            self.staged.clear()
            self.properties={'sha':headers['x-ms-meta-sourcesha256'],'uid':headers['x-ms-meta-uploadid'],
                             'md5':headers['x-ms-blob-content-md5']}
            if self.loss_commit_once:
                self.loss_commit_once=False
                raise ProtocolBlocked('NETWORK_UNAVAILABLE')
            return Response(201,{},b'')
        raise AssertionError((method,url))


class BlobBlockProtocolTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='t128-')
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'source.dat'
        self.path.write_bytes(bytes(range(256))*1400) # 358,400 bytes -> two blocks
        self.remote=MemoryAzureBlob()
        self.token=Token()
        self.blob=BlobBlockUpload(AzureRest(self.token,self.remote),'storage001','quarantine')
        self.plan=create_plan(self.path,'doc001')

    def blocked(self,code,func):
        with self.assertRaises(ProtocolBlocked) as e:func()
        self.assertEqual(str(e.exception),code)

    def test_01_plan_hash_and_block_numbers(self):
        self.assertEqual(self.plan['source_sha256'],hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual([x['index'] for x in self.plan['blocks']],[0,1])
    def test_02_source_md5(self):
        self.assertEqual(self.plan['content_md5'],base64.b64encode(hashlib.md5(self.path.read_bytes(),usedforsecurity=False).digest()).decode())
    def test_03_block_id_stable(self):
        self.assertEqual(self.plan,create_plan(self.path,'doc001'))
    def test_04_block_ids_same_encoded_length(self):
        self.assertEqual(len(set(map(lambda x:len(x['id']),self.plan['blocks']))),1)
    def test_05_id_changes_with_blob_id(self):
        self.assertNotEqual(self.plan['upload_id'],create_plan(self.path,'doc002')['upload_id'])
    def test_06_ids_change_with_source(self):
        self.path.write_bytes(b'Y'*358400)
        self.assertNotEqual(self.plan['upload_id'],create_plan(self.path,'doc001')['upload_id'])
    def test_07_unapproved_blob_id(self):
        self.blocked('INVALID_RESOURCE_IDENTIFIER',lambda:create_plan(self.path,'../secret'))
    def test_08_invalid_block_len(self):
        self.blocked('BLOB_BLOCK_SIZE_INVALID',lambda:create_plan(self.path,'doc001',block_bytes=8192))
    def test_09_too_many_blocks(self):
        self.path.write_bytes(b'x'*(MAX_FILE_BYTES+1))
        self.blocked('BLOB_SOURCE_SIZE_INVALID',lambda:create_plan(self.path,'doc001'))
    def test_10_empty_file(self):
        self.path.write_bytes(b'')
        self.blocked('BLOB_SOURCE_SIZE_INVALID',lambda:create_plan(self.path,'doc001'))
    def test_11_source_symlink(self):
        alias=Path(self.tmp.name)/'alias'
        alias.symlink_to(self.path)
        self.blocked('BLOB_SOURCE_OPEN_DENIED',lambda:create_plan(alias,'doc001'))
    def test_12_manifest_create_and_load(self):
        dest=Path(self.tmp.name)/'plan.json'
        save_plan(self.plan,dest)
        self.assertEqual(self.plan,load_plan(dest))
    def test_13_manifest_file_permissions(self):
        dest=Path(self.tmp.name)/'plan.json';save_plan(self.plan,dest)
        self.assertEqual(os.stat(dest).st_mode&0o777,0o600)
    def test_14_manifest_no_overwrite(self):
        dest=Path(self.tmp.name)/'plan.json';save_plan(self.plan,dest)
        self.blocked('BLOB_MANIFEST_ALREADY_EXISTS',lambda:save_plan(self.plan,dest))
    def test_15_manifest_symlink_rejected(self):
        dest=Path(self.tmp.name)/'plan.json';save_plan(self.plan,dest)
        link=Path(self.tmp.name)/'link';link.symlink_to(dest)
        self.blocked('BLOB_MANIFEST_READ_DENIED',lambda:load_plan(link))
    def test_16_manifest_poisoned_id(self):
        bad=json.loads(json.dumps(self.plan));bad['blocks'][0]['id']='evil'
        self.blocked('BLOB_MANIFEST_INVALID',lambda:self.blob.resume_upload(self.path,bad))
    def test_17_manifest_sha_poisoning(self):
        bad=json.loads(json.dumps(self.plan));bad['source_sha256']='0'*64
        self.blocked('BLOB_MANIFEST_INVALID',lambda:self.blob.resume_upload(self.path,bad))
    def test_18_manifest_duplicate_blocks(self):
        bad=json.loads(json.dumps(self.plan));bad['blocks'][1]['index']=0
        self.blocked('BLOB_MANIFEST_INVALID',lambda:self.blob.resume_upload(self.path,bad))
    def test_19_source_modified_before_upload(self):
        self.path.write_bytes(b'Z'*358400)
        self.blocked('BLOB_SOURCE_CHANGED',lambda:self.blob.resume_upload(self.path,self.plan))
        self.assertEqual(len(self.remote.calls),0)
    def test_20_stage_then_commit_and_readback(self):
        result=self.blob.resume_upload(self.path,self.plan)
        self.assertEqual(result['verified_blocks'],2)
        self.assertEqual(result['staged_blocks'],2)
        self.assertEqual(self.remote.blob,self.path.read_bytes())
    def test_21_stage_header_md5(self):
        self.blob.resume_upload(self.path,self.plan)
        stages=[c for c in self.remote.calls if 'comp=block&' in c[1]]
        self.assertEqual(len(stages),2)
        self.assertEqual(stages[0][2]['Content-MD5'],self.plan['blocks'][0]['md5'])
    def test_22_blob_identity_token(self):
        self.blob.resume_upload(self.path,self.plan)
        self.assertEqual(set(self.token.audiences),{'blob'})
    def test_23_commit_write_once(self):
        self.blob.resume_upload(self.path,self.plan)
        self.assertEqual(len([c for c in self.remote.calls if c[1].endswith('comp=blocklist') and c[0]=='PUT']),1)
    def test_24_second_attempt_is_read_only(self):
        self.blob.resume_upload(self.path,self.plan)
        first=len(self.remote.calls);stages=self.remote.new_blocks
        res=self.blob.resume_upload(self.path,self.plan)
        self.assertIn('ALREADY_COMMITTED',res['state'])
        self.assertEqual(stages,self.remote.new_blocks)
        self.assertTrue(all(c[0]!='PUT' for c in self.remote.calls[first:]))
    def test_25_stage_network_lost_then_resume(self):
        self.remote.loss_stage_once=True
        self.blocked('NETWORK_UNAVAILABLE',lambda:self.blob.resume_upload(self.path,self.plan))
        res=self.blob.resume_upload(self.path,self.plan)
        self.assertEqual(res['reused_blocks'],1)
        self.assertEqual(res['staged_blocks'],1)
    def test_26_restart_load_manifest_and_resume(self):
        dest=Path(self.tmp.name)/'plan.json'
        save_plan(self.plan,dest)
        self.remote.loss_stage_once=True
        self.blocked('NETWORK_UNAVAILABLE',lambda:self.blob.resume_upload(self.path,self.plan))
        other=BlobBlockUpload(AzureRest(self.token,self.remote),'storage001','quarantine')
        self.assertEqual(other.resume_upload(self.path,load_plan(dest))['reused_blocks'],1)
    def test_27_commit_ambiguous_no_blind_write(self):
        self.remote.loss_commit_once=True
        self.blocked('BLOB_COMMIT_OUTCOME_UNKNOWN_RECONCILE_REQUIRED',lambda:self.blob.resume_upload(self.path,self.plan))
        n=self.remote.new_blocks
        res=self.blob.resume_upload(self.path,self.plan)
        self.assertIn('ALREADY_COMMITTED',res['state'])
        self.assertEqual(self.remote.new_blocks,n)
    def test_28_uncommitted_partial_reuse(self):
        b=self.plan['blocks'][0]
        self.remote.staged[b['id']]=self.path.read_bytes()[:b['size']]
        r=self.blob.resume_upload(self.path,self.plan)
        self.assertEqual((r['staged_blocks'],r['reused_blocks']),(1,1))
    def test_29_remote_unknown_block_fail_closed(self):
        self.remote.block_list_unknown=True
        self.blocked('BLOB_UNEXPECTED_STAGED_BLOCK',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_30_remote_wrong_block_size(self):
        self.remote.staged[self.plan['blocks'][0]['id']]=self.path.read_bytes()[:BLOCK_BYTES]
        self.remote.staged[self.plan['blocks'][0]['id']]=b'X'*(BLOCK_BYTES//2)
        self.remote.block_list_wrong_size=True
        self.blocked('BLOB_UNEXPECTED_STAGED_BLOCK',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_31_remote_malformed_xml(self):
        self.remote.staged[self.plan['blocks'][0]['id']]=b'a'
        self.remote.malformed_list=True
        self.blocked('BLOB_BLOCK_LIST_MALFORMED',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_32_remote_extra_xml_section(self):
        self.remote.staged[self.plan['blocks'][0]['id']]=b'a'
        self.remote.malformed_block_count=True
        self.blocked('BLOB_BLOCK_LIST_MALFORMED',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_33_403_head_fail_closed(self):
        self.remote.deny_auth=True
        self.blocked('BLOB_HEAD_REJECTED',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_34_stage_429_fails_without_commit(self):
        self.remote.fail_stage_status=429
        self.blocked('BLOB_STAGE_NOT_CONFIRMED',lambda:self.blob.resume_upload(self.path,self.plan))
        self.assertIsNone(self.remote.blob)
    def test_35_commit_429_fails_without_claiming_success(self):
        self.remote.fail_commit_status=429
        self.blocked('BLOB_COMMIT_NOT_CONFIRMED',lambda:self.blob.resume_upload(self.path,self.plan))
        self.assertIsNone(self.remote.blob)
    def test_36_409_on_head_fails(self):
        self.remote.error_http=409
        self.blocked('BLOB_HEAD_REJECTED',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_37_existing_wrong_sha_conflict(self):
        self.blob.resume_upload(self.path,self.plan)
        self.remote.properties['sha']='0'*64
        self.blocked('BLOB_EXISTING_CONTENT_CONFLICT',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_38_existing_wrong_size_conflict(self):
        self.blob.resume_upload(self.path,self.plan)
        self.remote.blob+=b'extra'
        self.blocked('BLOB_EXISTING_CONTENT_CONFLICT',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_39_existing_wrong_md5_conflict(self):
        self.blob.resume_upload(self.path,self.plan)
        self.remote.head_missing_md5=True
        self.blocked('BLOB_EXISTING_CONTENT_CONFLICT',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_40_existing_modified_bytes_detected(self):
        self.blob.resume_upload(self.path,self.plan)
        self.remote.blob=b'Z'+self.remote.blob[1:]
        self.blocked('BLOB_READBACK_HASH_MISMATCH',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_41_range_status_must_be_206(self):
        self.blob.resume_upload(self.path,self.plan)
        self.remote.range_status=200
        self.blocked('BLOB_READBACK_RANGE_INVALID',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_42_wrong_content_range(self):
        self.blob.resume_upload(self.path,self.plan)
        self.remote.range_wrong_content_range=True
        self.blocked('BLOB_READBACK_RANGE_INVALID',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_43_get_data_corruption(self):
        self.blob.resume_upload(self.path,self.plan)
        self.remote.tamper_range=True
        self.blocked('BLOB_READBACK_HASH_MISMATCH',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_44_etag_changes_during_readback(self):
        self.blob.resume_upload(self.path,self.plan)
        self.remote.calls=[]
        self.remote.head_etag_change=True
        self.blocked('BLOB_ETAG_CHANGED_DURING_VERIFY',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_45_committed_other_blocks_blocked(self):
        self.remote.committed=[('YmFk',b'x')]
        self.blocked('BLOB_UNEXPECTED_COMMITTED_BLOCKS',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_46_manifest_source_mutated_after_plan(self):
        self.path.write_bytes(self.path.read_bytes()[:-1]+b'Q')
        self.blocked('BLOB_SOURCE_CHANGED',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_47_tampered_existing_committed_list(self):
        self.blob.resume_upload(self.path,self.plan)
        self.remote.committed.reverse()
        self.blocked('BLOB_COMMITTED_BLOCKS_MISMATCH',lambda:self.blob.resume_upload(self.path,self.plan))
    def test_48_all_64k_blocks_and_reload(self):
        p=create_plan(self.path,'doc001',block_bytes=65536)
        r=self.blob.resume_upload(self.path,p)
        self.assertEqual(r['verified_blocks'],6)
    def test_49_64MiB_boundary_count(self):
        # Exercise maximum supported size without allocating 64MiB of RAM.
        with open(self.path,'wb') as f:
            f.truncate(MAX_FILE_BYTES)
        p=create_plan(self.path,'doc001')
        self.assertEqual(len(p['blocks']),256)
    def test_50_missing_manifest_rejected(self):
        self.blocked('BLOB_MANIFEST_READ_DENIED',lambda:load_plan(Path(self.tmp.name)/'missing'))
    def test_51_existing_manifest_illegal_path_does_not_write(self):
        self.blocked('INVALID_RESOURCE_IDENTIFIER',lambda:BlobBlockUpload(AzureRest(self.token,self.remote),'bad..','quarantine'))
    def test_52_manifest_json_duplicate_keys(self):
        dest=Path(self.tmp.name)/'malformed.json'
        dest.write_bytes(b'{"schema":1,"schema":1}')
        self.blocked('MALFORMED_RESPONSE_JSON',lambda:load_plan(dest))
    def test_53_duplicate_put_stage_is_idempotent_by_id(self):
        b=self.plan['blocks'][0]
        data=self.path.read_bytes()[:b['size']]
        self.remote.staged[b['id']]=data
        self.remote.staged[b['id']]=data
        self.assertEqual(len(self.remote.staged),1)
        self.assertEqual(self.blob.resume_upload(self.path,self.plan)['reused_blocks'],1)
    def test_54_existing_blob_conflict_never_put(self):
        self.remote.blob=b'fake';self.remote.properties={'sha':'bad','uid':'bad','md5':'bad'}
        self.remote.committed=[('ZmFrZQ==',b'fake')]
        self.blocked('BLOB_EXISTING_CONTENT_CONFLICT',lambda:self.blob.resume_upload(self.path,self.plan))
        self.assertEqual(0,len([x for x in self.remote.calls if x[0]=='PUT']))
    def test_56_metadata_keys_are_valid_azure_identifiers(self):
        self.blob.resume_upload(self.path,self.plan)
        commit=next(c for c in self.remote.calls if c[0]=='PUT' and c[1].endswith('?comp=blocklist'))
        metadata=[k[len('x-ms-meta-'):] for k in commit[2] if k.startswith('x-ms-meta-')]
        self.assertEqual(set(metadata), {'sourcesha256','uploadid'})
        self.assertTrue(all(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', k) for k in metadata))
    def test_57_invalid_azure_container_name(self):
        self.blocked('BLOB_CONTAINER_NAME_INVALID',
                     lambda:BlobBlockUpload(AzureRest(self.token,self.remote),'storage001','Invalid_Container'))

    def test_55_manifest_block_hash_mismatch(self):
        tampered=json.loads(json.dumps(self.plan));tampered['blocks'][0]['sha256']='f'*64
        self.blocked('BLOB_SOURCE_CHANGED',lambda:self.blob.resume_upload(self.path,tampered))


if __name__=='__main__':unittest.main()
