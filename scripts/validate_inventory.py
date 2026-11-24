#!/usr/bin/env python3
"""Pure-stdlib validation of the design inventory; never contacts Azure."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / 'infra/azure-resource-inventory.json'

def validate(path=FILE):
    data = json.loads(Path(path).read_text('utf-8'))
    assert data['status'] == 'DRAFT_NOT_DEPLOYED', 'Inventory is not an Azure deployment proof'
    scope = data['scope']
    assert scope['departments'] * scope['roles_per_department'] == scope['actors'] == 42
    assert scope['requirements'] == 78 and scope['summary_variants'] == 84
    assert len(scope['devices']) == 3
    items = data['items']
    assert len(items) >= 20
    for item in items:
        assert item['type'].startswith('Microsoft.')
        assert item['proposed_quantity']
        assert item['decision_status'] in ('candidate','conditional','optional')
    needed = {
        'Microsoft.Web/sites', 'Microsoft.Storage/storageAccounts',
        'Microsoft.CognitiveServices/accounts', 'Microsoft.DocumentDB/databaseAccounts',
        'Microsoft.Search/searchServices', 'Microsoft.Network/privateEndpoints',
        'Microsoft.KeyVault/vaults', 'Microsoft.ServiceBus/namespaces',
    }
    assert needed <= {item['type'] for item in items}
    return len(items)

if __name__ == '__main__':
    print(f'INVENTORY_VALIDATION=PASS; RESOURCE_TYPE_ENTRIES={validate()}')
    print('AZURE_DEPLOYED=NOT_VERIFIED')
