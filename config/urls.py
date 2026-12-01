
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('home.urls')),
    path('shivaji-polytechnic-college/', include('colleges.shivaji_polytechnic_college.urls')),
    path('college_001/', RedirectView.as_view(
        url='/shivaji-polytechnic-college/',
        permanent=True,
        query_string=True,
    )),
    path('college_001/<path:path>', RedirectView.as_view(
        url='/shivaji-polytechnic-college/%(path)s',
        permanent=True,
        query_string=True,
    )),
]
