import asyncio
from app.local_first.cloud_database import get_private_cloud_session
from app.local_first.cloud_models import EncryptedCloudMemoryModel

async def test():
    try:
        async for s in get_private_cloud_session():
            m = EncryptedCloudMemoryModel(owner_id='test', ciphertext_payload='c', iv='i', auth_tag='t', media_type='text')
            s.add(m)
            await s.commit()
            print('SUCCESS_SAVED_CLOUD_MEMORY', m.id)
            break
    except Exception as e:
        import traceback
        traceback.print_exc()

if __name__ == '__main__':
    asyncio.run(test())
