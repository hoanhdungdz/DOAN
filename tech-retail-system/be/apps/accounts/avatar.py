"""Account-owned avatars; OAuth links never replace an uploaded image."""

from io import BytesIO
import uuid
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from common.schema import SessionResponseSerializer
from .models import UserAvatar
from .views import user_payload


class AvatarUpload(serializers.Serializer):
    image = serializers.FileField()


def sanitize_avatar(upload):
    if upload.size > 5 * 1024 * 1024:
        raise serializers.ValidationError({"image": "Ảnh đại diện tối đa 5 MB."})
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(upload) as original:
                if (
                    original.format not in {"JPEG", "PNG", "WEBP"}
                    or original.width * original.height > 16000000
                ):
                    raise ValueError()
                original.load()
                oriented = ImageOps.exif_transpose(original).convert("RGBA")
                # Flatten transparency and re-encode; discard metadata and embedded payloads.
                canvas = Image.new("RGB", oriented.size, "white")
                canvas.paste(oriented, mask=oriented.getchannel("A"))
                canvas = ImageOps.fit(canvas, (512, 512))
                output = BytesIO()
                canvas.save(output, "JPEG", quality=85)
                return output.getvalue()
    except (
        OSError,
        ValueError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise serializers.ValidationError(
            {"image": "Chọn ảnh JPG, PNG hoặc WEBP hợp lệ, tối đa 16 megapixel."}
        )


@method_decorator(never_cache, name="dispatch")
class AvatarView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def get_throttles(self):
        return [] if self.request.method in {"GET", "HEAD", "OPTIONS"} else super().get_throttles()

    @extend_schema(responses={(200, "image/jpeg"): OpenApiTypes.BINARY})
    def get(self, request):
        avatar = get_object_or_404(UserAvatar, user=request.user)
        response = HttpResponse(bytes(avatar.content), content_type="image/jpeg")
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Disposition"] = 'inline; filename="avatar.jpg"'
        return response

    @extend_schema(request=AvatarUpload, responses=SessionResponseSerializer)
    def post(self, request):
        data = AvatarUpload(data=request.data)
        data.is_valid(raise_exception=True)
        content = sanitize_avatar(data.validated_data["image"])
        UserAvatar.objects.update_or_create(
            user=request.user, defaults={"content": content, "version": uuid.uuid4()}
        )
        return Response({"user": user_payload(request.user)})

    @extend_schema(responses=SessionResponseSerializer)
    def delete(self, request):
        UserAvatar.objects.filter(user=request.user).delete()
        return Response({"user": user_payload(request.user)})
