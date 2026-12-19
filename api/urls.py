# Django
from django.urls import path

# Third Party
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from rest_framework.routers import DefaultRouter

# dbfv
from api.licenses import (
    LicenseLookupView,
    ValidLicensesView,
)
from api.payments import PaymentUpdateView
from api.settlements import (
    SettlementView,
    SubmissionStatusView,
)
from api.submissions import (
    CapabilitiesView,
    GymSubmissionCreateView,
    InternationalSubmissionCreateView,
    JudgeSubmissionCreateView,
    StarterSubmissionCreateView,
    SubmissionOptionsView,
)
from api.views import VIEWSETS


router = DefaultRouter()
for slug, viewset in VIEWSETS.items():
    # 'api-' prefix: names like gym-list/state-list belong to the web pages.
    router.register(slug, viewset, basename=f'api-{slug}')

urlpatterns = [
    path('schema/', SpectacularAPIView.as_view(), name='schema'),
    path('docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
    path('licenses/valid/', ValidLicensesView.as_view(), name='licenses-valid'),
    path('licenses/lookup/', LicenseLookupView.as_view(), name='licenses-lookup'),
    path('capabilities/', CapabilitiesView.as_view(), name='api-capabilities'),
    path('settlements/', SettlementView.as_view(), name='settlements'),
    path('submissions/status/', SubmissionStatusView.as_view(), name='submission-status'),
    path('submissions/payment/', PaymentUpdateView.as_view(), name='submission-payment'),
    path('submissions/options/', SubmissionOptionsView.as_view(), name='submission-options'),
    path('submissions/starter/', StarterSubmissionCreateView.as_view(), name='submission-starter-create'),
    path(
        'submissions/international/',
        InternationalSubmissionCreateView.as_view(),
        name='submission-international-create',
    ),
    path('submissions/gym/', GymSubmissionCreateView.as_view(), name='submission-gym-create'),
    path('submissions/judge/', JudgeSubmissionCreateView.as_view(), name='submission-judge-create'),
    *router.urls,
]
