// Adds the resources for voice, photos, memory and moderation to an existing FacilityAssist
// deployment (the base resources are created with the az steps in docs/architecture/09).
//
//   az deployment group create -g $RG -f infra/bicep/multimodal.bicep \
//     -p namePrefix=fa-dev apiPrincipalId=$API_MI_PRINCIPAL workerPrincipalId=$WRK_MI_PRINCIPAL \
//        openAiAccountName=$AOAI cosmosAccountName=$COSMOS storageAccountName=$STORAGE \
//        tenantContainers='["t-contoso"]'
//
// Everything uses Entra ID only (disableLocalAuth): the API's managed identity gets
// "Cognitive Services User" on Speech and Content Safety, and the worker's identity gets
// "Storage Blob Data Contributor" so it can write rendered PDF pages. No keys are created or stored.

@description('Short prefix for new resource names, e.g. fa-dev')
param namePrefix string
param location string = resourceGroup().location
@description('Object id of the API container app managed identity')
param apiPrincipalId string
@description('Object id of the worker managed identity; it needs write access to save PDF page images. Leave empty to skip.')
param workerPrincipalId string = ''
param openAiAccountName string
param cosmosAccountName string
param cosmosDatabaseName string = 'facility'
param storageAccountName string
@description('Per-tenant blob containers (t-<tenantId>); chat photos and illustrations in them expire. Add each tenant at onboarding.')
param tenantContainers array = []
@description('Days before chat photos, generated images and conversations are deleted')
param retentionDays int = 30
@description('Set to Disabled once private endpoints are in place (see docs/architecture/08)')
@allowed(['Enabled', 'Disabled'])
param publicNetworkAccess string = 'Enabled'
@description('Deploy gpt-image-1 (only for tenants that opt in to illustrations; check regional availability)')
param deployImageModel bool = true

var cognitiveServicesUser = 'a97b65f3-24c7-4388-baec-2e87135dc908'
var storageBlobDataContributor = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'

resource speech 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: '${namePrefix}-speech'
  location: location
  kind: 'SpeechServices'
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: '${namePrefix}-speech' // required for Entra ID auth and private endpoints
    disableLocalAuth: true
    publicNetworkAccess: publicNetworkAccess
  }
}

resource contentSafety 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: '${namePrefix}-safety'
  location: location
  kind: 'ContentSafety'
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: '${namePrefix}-safety'
    disableLocalAuth: true
    publicNetworkAccess: publicNetworkAccess
  }
}

resource apiCanUseSpeech 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(speech.id, apiPrincipalId, cognitiveServicesUser)
  scope: speech
  properties: {
    principalId: apiPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', cognitiveServicesUser)
  }
}

resource apiCanUseSafety 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(contentSafety.id, apiPrincipalId, cognitiveServicesUser)
  scope: contentSafety
  properties: {
    principalId: apiPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', cognitiveServicesUser)
  }
}

resource openAi 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = {
  name: openAiAccountName
}

resource imageModel 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = if (deployImageModel) {
  parent: openAi
  name: 'gpt-image-1'
  sku: { name: 'GlobalStandard', capacity: 1 }
  properties: {
    model: { format: 'OpenAI', name: 'gpt-image-1', version: '2025-04-15' }
  }
}

resource cosmos 'Microsoft.DocumentDB/databaseAccounts@2024-11-15' existing = {
  name: cosmosAccountName
}

resource conversations 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-11-15' = {
  name: '${cosmosAccountName}/${cosmosDatabaseName}/conversations'
  properties: {
    resource: {
      id: 'conversations'
      partitionKey: { paths: ['/tenantId'], kind: 'Hash' }
      defaultTtl: -1 // TTL on, set per item by the API (conversation_ttl_days)
      indexingPolicy: {
        indexingMode: 'consistent'
        includedPaths: [{ path: '/userId/?' }, { path: '/updatedAt/?' }]
        excludedPaths: [{ path: '/*' }] // turns are read by id, never queried
      }
    }
  }
  dependsOn: [cosmos]
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}

resource workerCanWritePages 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(workerPrincipalId)) {
  name: guid(storage.id, workerPrincipalId, storageBlobDataContributor)
  scope: storage
  properties: {
    principalId: workerPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataContributor)
  }
}

// Note: an account has one management policy; merge with any existing rules before deploying.
resource lifecycle 'Microsoft.Storage/storageAccounts/managementPolicies@2023-05-01' = if (!empty(tenantContainers)) {
  parent: storage
  name: 'default'
  properties: {
    policy: {
      rules: [
        {
          name: 'expire-chat-media'
          enabled: true
          type: 'Lifecycle'
          definition: {
            filters: {
              blobTypes: ['blockBlob']
              prefixMatch: flatten(map(tenantContainers, c => ['${c}/chat/', '${c}/generated/']))
            }
            actions: { baseBlob: { delete: { daysAfterModificationGreaterThan: retentionDays } } }
          }
        }
      ]
    }
  }
}

output speechEndpoint string = 'https://${speech.properties.customSubDomainName}.cognitiveservices.azure.com'
output contentSafetyEndpoint string = contentSafety.properties.endpoint
