"""EHR endpoint registry — vendor facts, in code.

A vendor's base URL, token URL and authorize URL are FACTS about that vendor.
They are identical for every tenant, they change only when the vendor changes
them, and they must be reviewable in a diff. So they live here — never in a
request payload, and never as free text a customer types into a database field.

What IS per-tenant stays per-tenant, in `connection.secrets` / `connection.config`:
    client_id, client_secret, practice_id, scope overrides.

Resolution is `(ehr, app_type, env)`:

    urls_for("athena", "system", "sandbox")
      -> {"base_url": "https://api.preview.platform.athenahealth.com",
          "auth_url":  "https://api.preview.platform.athenahealth.com/oauth2/v1/token", ...}

Adding a vendor's endpoints is a pull request, which is exactly the review gate
a production URL deserves.
"""
from typing import Literal

AppType = Literal["system", "provider", "patient"]
Env = Literal["sandbox", "production"]


EHR_REGISTRY: dict[str, dict] = {
    "athena": {
        "display_name": 'ATHENA',
        # Registered once with athenahealth. Shared by every member.
        "connection_fields": [
            {"name": "client_id", "label": "Client ID", "secret": True,
             "required": True,
             "help": "From the athenahealth developer portal, your app's Client ID."},
            {"name": "client_secret", "label": "Client Secret", "secret": True,
             "required": True, "input": "password",
             "help": "Stored encrypted. Never shown again after saving."},
        ],
        # Per clinic. This is the ONLY thing you type when onboarding a member.
        "member_fields": [
            {"name": "practice_id", "label": "Practice ID", "secret": False,
             "required": True, "placeholder": "195900",
             "help": "athenaNet practice id. Prefixes every API path: /v1/{practice_id}/..."},
        ],
        "sandbox_samples": {
            "patient_ids": [
                "12345", "67890", "20001", "20002", "20003", "20004",
                "20005", "20006", "20007", "20008", "20009", "20010",
            ],
            "patient_search": {
                "last_name": "Gonzalez", "first_name": "Maria", "dob": "1988-03-14",
            },
        },
        "system": {
            "sandbox": {
                "base_url": 'https://api.preview.platform.athenahealth.com',
                "auth_url": 'https://api.preview.platform.athenahealth.com/oauth2/v1/token',
                "auth_style": 'basic',
            },
            "production": {
                "base_url": 'https://api.platform.athenahealth.com',
                "auth_url": 'https://api.platform.athenahealth.com/oauth2/v1/token',
                "auth_style": 'basic',
            },
        },
        "provider": {
            "sandbox": {
                "base_url": 'https://api.preview.platform.athenahealth.com',
                "auth_url": 'https://myidentity-support.platform.athenahealth.com/oauth2/v1/token',
                "authorize_url": 'https://myidentity-support.platform.athenahealth.com/oauth2/v1/authorize',
                "auth_style": 'basic',
            },
            "production": {
                "base_url": 'https://api.platform.athenahealth.com',
                "auth_url": 'https://myidentity.platform.athenahealth.com/oauth2/v1/token',
                "authorize_url": 'https://myidentity-support.platform.athenahealth.com/oauth2/v1/authorize',
                "auth_style": 'basic',
            },
        },
        "patient": {
            "sandbox": {
                "base_url": 'https://api.preview.platform.athenahealth.com',
                "auth_url": 'https://myidentity-support.platform.athenahealth.com/oauth2/v1/token',
                "authorize_url": 'https://myidentity-support.platform.athenahealth.com/oauth2/v1/authorize',
                "auth_style": 'basic',
            },
            "production": {
                "base_url": 'https://api.platform.athenahealth.com',
                "auth_url": 'https://myidentity.platform.athenahealth.com/oauth2/v1/token',
                "authorize_url": 'https://myidentity-support.platform.athenahealth.com/oauth2/v1/authorize',
                "auth_style": 'basic',
            },
        },
    },

    "eclinicalworks": {
        "display_name": 'ECLINICALWORKS',
        # A client id is ALL you enter. eCW authorises backend apps by public
        # key, so the bridge generates the keypair itself and publishes the
        # public half at a JWKS URL you register with them — the private half
        # never leaves this service, and never passes through a clipboard.
        "connection_fields": [
            {"name": "client_id", "label": "Client ID", "secret": True,
             "required": True,
             "help": "The app id issued by eClinicalWorks for your registered app."},
        ],
        "member_fields": [
            {"name": "practice_id", "label": "Practice ID", "secret": False,
             "required": True, "placeholder": "ECW-PRACTICE-1",
             "help": "Prefixes every FHIR path: /{practice_id}/Patient/..."},
        ],
        "sandbox_samples": {
            "patient_ids": ["ecw-pat-%03d" % i for i in range(1, 13)],
            "patient_search": {"last_name": "Whitfield", "first_name": "Eleanor",
                               "dob": "1962-04-18"},
        },
        "system": {
            "sandbox": {
                "base_url": 'https://staging-fhir.ecwcloud.com/fhir/r4',
                "auth_url": 'https://staging-oauthserver.ecwcloud.com/oauth/oauth2/token',
                "auth_style": 'jwt_assertion',
            },
            "production": {
                "base_url": 'https://fhir4.eclinicalworks.com/fhir/r4',
                "auth_url": 'https://oauthserver.eclinicalworks.com/oauth/oauth2/token',
                "auth_style": 'jwt_assertion',
            },
        },
        "provider": {
            "sandbox": {
                "base_url": 'https://staging-fhir.ecwcloud.com/fhir/r4',
                "auth_url": 'https://staging-oauthserver.ecwcloud.com/oauth/oauth2/token',
                "authorize_url": 'https://staging-oauthserver.ecwcloud.com/oauth/oauth2/authorize',
                "auth_style": 'jwt_assertion',
            },
            "production": {
                "base_url": 'https://fhir4.eclinicalworks.com/fhir/r4',
                "auth_url": 'https://oauthserver.eclinicalworks.com/oauth/oauth2/token',
                "authorize_url": 'https://oauthserver.eclinicalworks.com/oauth/oauth2/authorize',
                "auth_style": 'jwt_assertion',
            },
        },
    },

    "openepic": {
        "display_name": 'Open EPIC',
        "system": {
            "sandbox": {
                "base_url": 'https://fhir.epic.com/interconnect-fhir-oauth',
                "auth_url": 'https://fhir.epic.com/interconnect-fhir-oauth/oauth2/token',
                "auth_style": 'basic',
            },
        },
        "provider": {
            "sandbox": {
                "base_url": 'https://fhir.epic.com/interconnect-fhir-oauth',
                "auth_url": 'https://fhir.epic.com/interconnect-fhir-oauth/oauth2/token',
                "authorize_url": 'https://fhir.epic.com/interconnect-fhir-oauth/oauth2/authorize',
                "auth_style": 'basic',
            },
            "production": {
                "base_url": 'https://fhir.epic.com/interconnect-fhir-oauth',
                "auth_url": 'https://fhir.epic.com/interconnect-fhir-oauth/oauth2/token',
                "authorize_url": 'https://fhir.epic.com/interconnect-fhir-oauth/oauth2/authorize',
                "auth_style": 'basic',
            },
        },
        "patient": {
            "sandbox": {
                "base_url": 'https://fhir.epic.com/interconnect-fhir-oauth',
                "auth_url": 'https://fhir.epic.com/interconnect-fhir-oauth/oauth2/token',
                "authorize_url": 'https://fhir.epic.com/interconnect-fhir-oauth/oauth2/authorize',
                "auth_style": 'basic',
            },
            "production": {
                "base_url": 'https://fhir.epic.com/interconnect-fhir-oauth',
                "auth_url": 'https://fhir.epic.com/interconnect-fhir-oauth/oauth2/token',
                "authorize_url": 'https://fhir.epic.com/interconnect-fhir-oauth/oauth2/authorize',
                "auth_style": 'basic',
            },
        },
    },

    "cerner": {
        "display_name": 'CERNER',
        "system": {
            "sandbox": {
                "base_url": 'https://fhir-ehr-code.cerner.com/r4/{tenant}',
                "auth_url": 'https://authorization.cerner.com/tenants/{tenant}/hosts/fhir-ehr-code.cerner.com/protocols/oauth2/profiles/smart-v1/token',
                "auth_style": 'basic',
            },
            "production": {
                "base_url": 'https://fhir-ehr.cerner.com/r4/{tenant}',
                "auth_url": 'https://authorization.cerner.com/tenants/{tenant}/hosts/fhir-ehr.cerner.com/protocols/oauth2/profiles/smart-v1/token',
                "auth_style": 'basic',
            },
        },
        "provider": {
            "sandbox": {
                "base_url": 'https://fhir-ehr.sandboxcerner.com/r4/{tenant}',
                "auth_url": 'https://authorization.sandboxcerner.com/tenants/{tenant}/protocols/oauth2/profiles/smart-v1/token',
                "authorize_url": 'https://authorization.sandboxcerner.com/tenants/{tenant}/protocols/oauth2/profiles/smart-v1/personas/provider/authorize',
                "auth_style": 'basic',
            },
            "production": {
                "base_url": 'https://fhir-ehr.cerner.com/r4/{tenant}',
                "auth_url": 'https://authorization.cerner.com/tenants/{tenant}/protocols/                    oauth2/profiles/smart-v1/token',
                "authorize_url": 'https://authorization.cerner.com/tenants/{tenant}/protocols/oauth2/profiles/smart-v1/personas/provider/authorize',
                "auth_style": 'basic',
            },
        },
        "patient": {
            "sandbox": {
                "base_url": 'https://fhir-ehr.sandboxcerner.com/r4/{tenant}',
                "auth_url": 'https://authorization.sandboxcerner.com/tenants/{tenant}/protocols/oauth2/profiles/smart-v1/token',
                "authorize_url": 'https://authorization.sandboxcerner.com/tenants/{tenant}/protocols/oauth2/profiles/smart-v1/personas/provider/authorize',
                "auth_style": 'basic',
            },
            "production": {
                "base_url": 'https://fhir-ehr.cerner.com/r4/{tenant}',
                "auth_url": 'https://fhir-ehr.cerner.com/r4/tenants/{tenant}/protocols/oauth2/profiles/smart-v1/token',
                "authorize_url": 'https://fhir-ehr.cerner.com/r4/tenants/{tenant}/protocols/oauth2/profiles/smart-v1/personas/provider/authorize',
                "auth_style": 'basic',
            },
        },
    },

    "nextgen": {
        "display_name": 'NEXTGEN',
        "system": {
            "sandbox": {
                "base_url": 'https://nativeapi.nextgen.com/nge/prod/nge-api/api',
                "auth_url": 'https://nativeapi.nextgen.com/nge/prod/nge-oauth/token',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://nativeapi.nextgen.com/nge/prod/nge-api/api',
                "auth_url": 'https://nativeapi.nextgen.com/nge/prod/nge-oauth/token',
                "auth_style": 'post',
            },
        },
        "patient": {
            "sandbox": {
                "base_url": 'https://nativeapi.nextgen.com/nge/prod/nge-api/api',
                "auth_url": 'https://nativeapi.nextgen.com/nge/prod/patient-oauth/token',
                "authorize_url": 'https://nativeapi.nextgen.com/nge/prod/patient-oauth/authorize',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://nativeapi.nextgen.com/nge/prod/nge-api/api',
                "auth_url": 'https://nativeapi.nextgen.com/nge/prod/patient-oauth/token',
                "authorize_url": 'https://nativeapi.nextgen.com/nge/prod/patient-oauth/authorize',
                "auth_style": 'post',
            },
        },
    },

    "openemr": {
        "display_name": 'Open EMR',
        "system": {
            "sandbox": {
                "base_url": 'https://open-emr.thinkitive.dev/apis/default',
                "auth_url": 'https://open-emr.thinkitive.dev/oauth2/default/token',
                "auth_style": 'post',
            },
        },
    },

    "elationemr": {
        "display_name": 'ELATIONEMR',
        "system": {
            "sandbox": {
                "base_url": 'https://sandbox.elationemr.com/api/2.0',
                "auth_url": 'https://sandbox.elationemr.com/api/2.0/oauth2/token',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://app.elationemr.com/api/2.0',
                "auth_url": 'https://app.elationemr.com/api/2.0/oauth2/token',
                "auth_style": 'post',
            },
        },
    },

    "kareotebra": {
        "display_name": 'Kareo Tebra',
        "system": {
            "sandbox": {
                "base_url": 'https://webservice.kareo.com/services/soap/2.1/KareoServices.svc?singleWsdl',
                "auth_url": 'https://webservice.kareo.com/services/soap/2.1/KareoServices.svc?singleWsdl',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://webservice.kareo.com/services/soap/2.1/KareoServices.svc?singleWsdl',
                "auth_url": 'https://webservice.kareo.com/services/soap/2.1/KareoServices.svc?singleWsdl',
                "auth_style": 'post',
            },
        },
    },

    "kareotebrafhir": {
        "display_name": 'Kareo Tebra FHIR',
        "system": {
            "sandbox": {
                "base_url": 'https://fhir.prd.cloud.tebra.com/fhir-sandbox-request',
                "auth_url": 'https://fhir.prd.cloud.tebra.com/smartauthsandbox/oauth/token',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://fhir.prd.cloud.tebra.com/fhir-request',
                "auth_url": 'https://fhir.prd.cloud.tebra.com/smartauth/oauth/token',
                "auth_style": 'post',
            },
        },
    },

    "advancedmd": {
        "display_name": 'ADVANCEDMD',
        "system": {
            "sandbox": {
                "base_url": 'https://partnerlogin.advancedmd.com/practicemanager/xmlrpc/processrequest.aspx',
                "auth_url": '',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://partnerlogin.advancedmd.com/practicemanager/xmlrpc/processrequest.aspx',
                "auth_url": '',
                "auth_style": 'post',
            },
        },
    },

    "intakeq": {
        "display_name": 'INTAKEQ',
        "system": {
            "sandbox": {
                "base_url": 'https://intakeq.com/api/v1',
                "auth_url": 'https://intakeq.com/api/v1',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://intakeq.com/api/v1',
                "auth_url": 'https://intakeq.com/api/v1',
                "auth_style": 'post',
            },
        },
    },

    "healthie": {
        "display_name": 'HEALTHIE',
        "system": {
            "sandbox": {
                "base_url": 'https://staging-api.gethealthie.com/graphql',
                "auth_url": 'https://staging-api.gethealthie.com/graphql',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://api.gethealthie.com/graphql',
                "auth_url": 'https://api.gethealthie.com/graphql',
                "auth_style": 'post',
            },
        },
    },

    "pointclickcare": {
        "display_name": 'PointClickCare',
        "system": {
            "sandbox": {
                "base_url": 'https://connect2.pointclickcare.com/api',
                "auth_url": 'https://connect2.pointclickcare.com/auth/token',
                "authorize_url": 'https://connect2.pointclickcare.com/auth/login',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://connect2.pointclickcare.com/api',
                "auth_url": 'https://connect2.pointclickcare.com/auth/token',
                "authorize_url": 'https://connect2.pointclickcare.com/auth/login',
                "auth_style": 'post',
            },
        },
        "provider": {
            "sandbox": {
                "base_url": 'https://connect.pointclickcare.com/api',
                "auth_url": 'https://connect.pointclickcare.com/auth/token',
                "authorize_url": 'https://connect.pointclickcare.com/auth/login',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://connect.pointclickcare.com/api',
                "auth_url": 'https://connect.pointclickcare.com/auth/token',
                "authorize_url": 'https://connect.pointclickcare.com/auth/login',
                "auth_style": 'post',
            },
        },
    },

    "officepracticum": {
        "display_name": 'Office Practicum',
        "system": {
            "sandbox": {
                "base_url": 'https://applications-dev.op.healthcare',
                "auth_url": 'https://keycloak-dev.op.healthcare/2/auth/realms',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://applications-dev.op.healthcare',
                "auth_url": 'https://keycloak-dev.op.healthcare/2/auth/realms',
                "auth_style": 'post',
            },
        },
    },

    "officeally": {
        "display_name": 'Office Ally',
    },

    "wellsky": {
        "display_name": 'WellSky',
        "system": {
            "sandbox": {
                "base_url": 'https://wellsky.dynamicfhir.com/fhir/r4',
                "auth_url": 'https://wellsky.dynamicfhir.com/oauth/accesstoken',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://wellsky.dynamicfhir.com/fhir/r4',
                "auth_url": 'https://wellsky.dynamicfhir.com/oauth/accesstoken',
                "auth_style": 'post',
            },
        },
    },

    "welkin": {
        "display_name": 'WELKIN',
        "system": {
            "sandbox": {
                "base_url": 'https://api.live.welkincloud.io',
                "auth_url": 'https://api.live.welkincloud.io',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://api.live.welkincloud.io',
                "auth_url": 'https://api.live.welkincloud.io',
                "auth_style": 'post',
            },
        },
    },

    "drchrono": {
        "display_name": 'DRCHRONO',
        "system": {
            "sandbox": {
                "base_url": 'https://app.drchrono.com/api',
                "auth_url": 'https://drchrono.com/o/token/',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://app.drchrono.com/api',
                "auth_url": 'https://drchrono.com/o/token/',
                "auth_style": 'post',
            },
        },
        "provider": {
            "sandbox": {
                "base_url": 'https://app.drchrono.com/api',
                "auth_url": 'https://drchrono.com/o/token/',
                "authorize_url": 'https://drchrono.com/o/authorize/',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://app.drchrono.com/api',
                "auth_url": 'https://drchrono.com/o/token/',
                "authorize_url": 'https://drchrono.com/o/authorize/',
                "auth_style": 'post',
            },
        },
        "patient": {
            "sandbox": {
                "base_url": 'https://app.drchrono.com/api',
                "auth_url": 'https://drchrono.com/o/token/',
                "authorize_url": 'https://drchrono.com/o/authorize/',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://app.drchrono.com/api',
                "auth_url": 'https://drchrono.com/o/token/',
                "authorize_url": 'https://drchrono.com/o/authorize/',
                "auth_style": 'post',
            },
        },
    },

    "canvas": {
        "display_name": 'Canvas Medical',
        "system": {
            "sandbox": {
                "base_url": 'https://fumage-{tenant}.canvasmedical.com',
                "auth_url": 'https://{tenant}.canvasmedical.com/auth/token/',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://fumage-{tenant}.canvasmedical.com',
                "auth_url": 'https://{tenant}.canvasmedical.com/auth/token/',
                "auth_style": 'post',
            },
        },
        "provider": {
            "sandbox": {
                "base_url": 'https://fumage-{tenant}.canvasmedical.com',
                "auth_url": 'https://{tenant}.canvasmedical.com/auth/token/',
                "authorize_url": 'https://{tenant}.canvasmedical.com/auth/authorize/',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://fumage-{tenant}.canvasmedical.com',
                "auth_url": 'https://{tenant}.canvasmedical.com/auth/token/',
                "authorize_url": 'https://{tenant}.canvasmedical.com/auth/authorize/',
                "auth_style": 'post',
            },
        },
        "patient": {
            "sandbox": {
                "base_url": 'https://fumage-{tenant}.canvasmedical.com',
                "auth_url": 'https://{tenant}.canvasmedical.com/auth/token/',
                "authorize_url": 'https://{tenant}.canvasmedical.com/auth/authorize/',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://fumage-{tenant}.canvasmedical.com',
                "auth_url": 'https://{tenant}.canvasmedical.com/auth/token/',
                "authorize_url": 'https://{tenant}.canvasmedical.com/auth/authorize/',
                "auth_style": 'post',
            },
        },
    },

    "modmed": {
        "display_name": 'ModMed',
        "system": {
            "sandbox": {
                "base_url": 'https://stage.ema-api.com/ema-dev/firm/{tenant}/ema/fhir/v2',
                "auth_url": 'https://stage.ema-api.com/ema-dev/firm/{tenant}/ema/ws/oauth2/grant',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://prod.ema-api.com/ema/firm/{tenant}/ema/fhir/v2',
                "auth_url": 'https://prod.ema-api.com/ema/firm/{tenant}/ema/ws/oauth2/grant',
                "auth_style": 'post',
            },
        },
    },

    "veradigmfhir": {
        "display_name": 'Veradigm FHIR (Read-only)',
        "system": {
            "sandbox": {
                "base_url": 'https://fhir.fhirpoint.open.allscripts.com/fhirroute/fhir/CP00101',
                "auth_url": 'https://fhir.fhirpoint.open.allscripts.com/fhirroute/authorizationV2/CP00101/connect/token',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://fhir.fhirpoint.open.allscripts.com/fhirroute/fhir/CP00101',
                "auth_url": 'https://fhir.fhirpoint.open.allscripts.com/fhirroute/authorizationV2/CP00101/connect/token',
                "auth_style": 'post',
            },
        },
    },

    "unityveradigm": {
        "display_name": 'Veradigm Unity',
        "system": {
            "sandbox": {
                "base_url": 'https://{tenant}.open.allscripts.com/Unity/UnityService.svc/json/MagicJson',
                "auth_url": 'https://{tenant}.open.allscripts.com/Unity/UnityService.svc/json/GetToken',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://{tenant}.open.allscripts.com/Unity/UnityService.svc/json/MagicJson',
                "auth_url": 'https://{tenant}.open.allscripts.com/Unity/UnityService.svc/json/GetToken',
                "auth_style": 'post',
            },
        },
    },

    "greenwayfhir": {
        "display_name": 'Greenway Health FHIR',
        "system": {
            "sandbox": {
                "base_url": 'https://fhir-api.fhirprod.aws.greenwayhealth.com/fhir/R4/{tenant}',
                "auth_url": 'https://fhir-api.fhirprod.aws.greenwayhealth.com/fhir/R4/{tenant}/token',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://fhir-api.fhirprod.aws.greenwayhealth.com/fhir/R4/{tenant}',
                "auth_url": 'https://fhir-api.fhirprod.aws.greenwayhealth.com/fhir/R4/{tenant}/token',
                "auth_style": 'post',
            },
        },
    },

    "meditech": {
        "display_name": 'MEDITECH Expanse',
        "system": {
            "sandbox": {
                "base_url": 'https://greenfield-prod-apis.meditech.com/v2/uscore/STU6',
                "auth_url": 'https://greenfield-prod-apis.meditech.com/oauth/token',
                "authorize_url": 'https://greenfield-prod-apis.meditech.com/oauth/authorize',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://greenfield-prod-apis.meditech.com/v2/uscore/STU6',
                "auth_url": 'https://greenfield-prod-apis.meditech.com/oauth/token',
                "authorize_url": 'https://greenfield-prod-apis.meditech.com/oauth/authorize',
                "auth_style": 'post',
            },
        },
    },

    "practicefusion": {
        "display_name": 'Practice Fusion',
        "system": {
            "sandbox": {
                "base_url": '{tenant}',
                "auth_url": '{tenant}/token',
                "auth_style": 'post',
            },
            "production": {
                "base_url": '{tenant}',
                "auth_url": '{tenant}/token',
                "auth_style": 'post',
            },
        },
    },

    "nextech": {
        "display_name": 'Nextech',
        "system": {
            "sandbox": {
                "base_url": 'https://select.nextech-api.com/api/r4',
                "auth_url": 'https://login.microsoftonline.com/nextech-api.com/oauth2/token',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://select.nextech-api.com/api/r4',
                "auth_url": 'https://login.microsoftonline.com/nextech-api.com/oauth2/token',
                "auth_style": 'post',
            },
        },
    },

    "cerbo": {
        "display_name": 'Cerbo (MD HQ)',
        "system": {
            "sandbox": {
                "base_url": 'https://{tenant}.md-hq.com/api/v1',
                "auth_url": '',
                "auth_style": 'post',
            },
            "production": {
                "base_url": 'https://{tenant}.md-hq.com/api/v1',
                "auth_url": '',
                "auth_style": 'post',
            },
        },
    },

    "medhost": {
        "display_name": 'MEDHOST',
        "system": {
            "sandbox": {
                "base_url": '{tenant}',
                "auth_url": 'https://api.mhdi10xasayd.com/smart/oauth2/token',
                "authorize_url": 'https://api.mhdi10xasayd.com/smart/oauth2/auth',
                "auth_style": 'post',
            },
            "production": {
                "base_url": '{tenant}',
                "auth_url": 'https://api.mhdi10xasayd.com/smart/oauth2/token',
                "authorize_url": 'https://api.mhdi10xasayd.com/smart/oauth2/auth',
                "auth_style": 'post',
            },
        },
    },

    # The credential-free connector used by tests. No network, so no URLs.
    "demo": {
        "display_name": "Demo EHR",
        "connection_fields": [],   # nothing to enter — that is the point of it
        "member_fields": [],
        # The demo connector synthesises a patient for ANY id, so these are
        # just convenient starting points.
        "sandbox_samples": {
            "patient_ids": [f"demo-{i:03d}" for i in range(1, 13)],
            "patient_search": {"last_name": "Hopper", "first_name": "Grace"},
        },
        "system": {
            "sandbox": {"base_url": "", "auth_url": "", "auth_style": "none"},
            "production": {"base_url": "", "auth_url": "", "auth_style": "none"},
        },
    },
}


class UnknownEHR(KeyError):
    pass


def urls_for(ehr: str, app_type: str = "system", env: str = "sandbox") -> dict:
    """Resolve a vendor's endpoints. Raises rather than silently returning ''.

    A missing entry is a configuration bug that must surface at connection
    setup, not as a request to `https://None/v1/...` three layers down.
    """
    vendor = EHR_REGISTRY.get(ehr)
    if vendor is None:
        raise UnknownEHR(
            f"{ehr!r} has no entry in constants.EHR_REGISTRY "
            f"(known: {', '.join(sorted(k for k in EHR_REGISTRY))})"
        )
    by_env = vendor.get(app_type)
    if by_env is None:
        raise UnknownEHR(
            f"{ehr!r} has no {app_type!r} app type "
            f"(has: {', '.join(k for k in vendor if k != 'display_name')})"
        )
    urls = by_env.get(env)
    if urls is None:
        raise UnknownEHR(f"{ehr!r}/{app_type!r} has no {env!r} environment")
    return urls


RESERVED = {"display_name", "connection_fields", "member_fields",
            "sandbox_samples"}


def connection_fields(ehr: str) -> list[dict]:
    """App-level fields — entered once, when the EHR app is registered."""
    return EHR_REGISTRY.get(ehr, {}).get("connection_fields", [])


def member_fields(ehr: str) -> list[dict]:
    """Per-member fields — the only thing typed when onboarding a practice."""
    return EHR_REGISTRY.get(ehr, {}).get("member_fields", [])


def fields_for(ehr: str, level: str = "connection") -> list[dict]:
    return connection_fields(ehr) if level == "connection" else member_fields(ehr)


def split_fields(ehr: str, values: dict, level: str = "connection") -> tuple[dict, dict]:
    """Split submitted values into (config, secrets) using the spec.

    A field's destination is declared once, in the spec — so a credential can
    never accidentally land in the non-encrypted `config` column, and a field
    from the wrong level is ignored rather than silently stored.
    """
    config, secrets = {}, {}
    by_name = {f["name"]: f for f in fields_for(ehr, level)}
    for name, value in values.items():
        spec = by_name.get(name)
        if spec is None or value in (None, ""):
            continue
        (secrets if spec.get("secret") else config)[name] = value
    return config, secrets


def sandbox_samples(ehr: str, env: str) -> dict:
    """Prefill values for the admin's try-it-out console.

    Returns {} for anything other than sandbox. That is a safety rule, not an
    oversight: a production console must never be pre-loaded with identifiers,
    because a half-remembered sample id typed against a live practice is a real
    patient's chart.
    """
    if env != "sandbox":
        return {}
    return EHR_REGISTRY.get(ehr, {}).get("sandbox_samples", {})


def display_name(ehr: str) -> str:
    return EHR_REGISTRY.get(ehr, {}).get("display_name", ehr)


def known_ehrs() -> list[str]:
    return sorted(EHR_REGISTRY)


def has_endpoints(ehr: str) -> bool:
    """False when the registry carries the vendor's NAME but no usable URLs.

    Several vendors were recorded ahead of onboarding with every field null.
    Offering them in a form would produce a connector that can never make a
    call, so the admin filters on this.
    """
    return bool(app_types(ehr))


def needs_keypair(ehr: str) -> bool:
    """True when this vendor authorises by public key rather than a secret.

    The admin generates a keypair for these at creation and shows the JWKS URL
    instead of asking anyone to paste a PEM.
    """
    for app_type in app_types(ehr):
        for cfg in (EHR_REGISTRY[ehr][app_type] or {}).values():
            if cfg.get("auth_style") == "jwt_assertion":
                return True
    return False


def needs_tenant(ehr: str) -> bool:
    """True when this vendor's hosts carry a {tenant} placeholder, so a member
    must supply one before any URL can be built."""
    for app_type in app_types(ehr):
        for cfg in (EHR_REGISTRY[ehr][app_type] or {}).values():
            if "{tenant}" in (cfg.get("base_url", "") + cfg.get("auth_url", "")):
                return True
    return False


def app_types(ehr: str) -> list[str]:
    """The app types this vendor actually offers — the dropdown's options."""
    vendor = EHR_REGISTRY.get(ehr, {})
    return sorted(k for k in vendor if k not in RESERVED)


def envs_for(ehr: str, app_type: str) -> list[str]:
    """The environments configured for this vendor/app type."""
    return sorted((EHR_REGISTRY.get(ehr, {}).get(app_type) or {}))


APP_TYPE_LABELS = {
    "system": "System (backend, client_credentials)",
    "provider": "Provider (user login, authorization_code)",
    "patient": "Patient (patient login, authorization_code)",
}

ENV_LABELS = {"sandbox": "Sandbox / Preview", "production": "Production"}
